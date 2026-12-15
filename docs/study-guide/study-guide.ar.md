# دليل دراسة TaticAnalytics

**اللغة:** [English](study-guide.en.md) · [Português (Brasil)](study-guide.pt-BR.md) · [Español](study-guide.es.md) · [Italiano](study-guide.it.md) · [Deutsch](study-guide.de.md) · [Français](study-guide.fr.md) · العربية · [جميع اللغات](README.md)

[فهرس التوثيق](../README.md) · [ملف README للمشروع](../../README.md)

يحوّل مشروع TaticAnalytics بيانات تتبّع كرة القدم إلى المسافة المقطوعة والسرعة القصوى لكل لاعب، ونسب الاستحواذ على الكرة، وheatmap (خريطة حرارية، وهي شبكة تعرض الوقت المتراكم في كل خلية من الملعب). يستخدم هذا الدليل المشروع بوصفه مرجعاً عملياً للتعلّم؛ فيرشدك إلى أين تدرس، وكيف تدرس، وكيف تبدأ ببناء مشروع مماثل.

## جدول المحتويات

- [لمن هذا الدليل](#لمن-هذا-الدليل)
- [الجزء 1: أين تدرس](#الجزء-1-أين-تدرس)
  - [الأجزاء الثلاثة](#الأجزاء-الثلاثة)
  - [كيف تتدفق البيانات](#كيف-تتدفق-البيانات)
  - [خريطة نواة Java](#خريطة-نواة-java)
  - [خريطة الواجهة الأمامية](#خريطة-الواجهة-الأمامية)
  - [خريطة خط معالجة الرؤية الحاسوبية](#خريطة-خط-معالجة-الرؤية-الحاسوبية)
  - [أين يوجد كل موضوع في docs/README.md](#أين-يوجد-كل-موضوع-في-docsreadmemd)
- [الجزء 2: كيف تدرس](#الجزء-2-كيف-تدرس)
  - [الخطوة 0: تشغيل المشروع](#الخطوة-0-تشغيل-المشروع)
  - [الخطوة 1: عقد Tracking JSON v1](#الخطوة-1-عقد-tracking-json-v1)
  - [الخطوة 2: نموذج المجال وعدم القابلية للتغيير](#الخطوة-2-نموذج-المجال-وعدم-القابلية-للتغيير)
  - [الخطوة 3: تحميل المدخلات والتحقق من صحتها](#الخطوة-3-تحميل-المدخلات-والتحقق-من-صحتها)
  - [الخطوة 4: أول مقياس وقاعدة الاستمرارية](#الخطوة-4-أول-مقياس-وقاعدة-الاستمرارية)
  - [الخطوة 5: نمط Strategy](#الخطوة-5-نمط-strategy)
  - [الخطوة 6: نمط Observer](#الخطوة-6-نمط-observer)
  - [الخطوة 7: واجهة برمجة التطبيقات REST وحقن التبعيات ومعالجة الأخطاء](#الخطوة-7-واجهة-برمجة-التطبيقات-rest-وحقن-التبعيات-ومعالجة-الأخطاء)
  - [الخطوة 8: عمليات الرفع والتزامن والمباريات المجمدة](#الخطوة-8-عمليات-الرفع-والتزامن-والمباريات-المجمدة)
  - [الخطوة 9: الاختبارات والتكامل المستمر](#الخطوة-9-الاختبارات-والتكامل-المستمر)
  - [الخطوة 10: النواة كملف JAR](#الخطوة-10-النواة-كملف-jar)
  - [الخطوة 11: خط معالجة الرؤية الحاسوبية](#الخطوة-11-خط-معالجة-الرؤية-الحاسوبية)
  - [الخطوة 12: الواجهة الأمامية JavaFX وعميل HTTP الخاص بها](#الخطوة-12-الواجهة-الأمامية-javafx-وعميل-http-الخاص-بها)
  - [الخطوة 13: الرفع مع عرض التقدم وحالات اللوحات](#الخطوة-13-الرفع-مع-عرض-التقدم-وحالات-اللوحات)
- [الجزء 3: كيف تبدأ البناء](#الجزء-3-كيف-تبدأ-البناء)
  - [المراحل](#المراحل)
  - [قرارات تستحق الاقتداء](#قرارات-تستحق-الاقتداء)
  - [الأخطاء الشائعة](#الأخطاء-الشائعة)
- [مسرد المصطلحات](#مسرد-المصطلحات)
- [المراجع الرسمية](#المراجع-الرسمية)
- [ما لا يفعله المشروع بعد](#ما-لا-يفعله-المشروع-بعد)

## لمن هذا الدليل

أنت تريد التعلّم عبر قراءة وتشغيل مشروع حقيقي صغير متعدد اللغات، ثم بناء نسختك الخاصة منه.

**ينبغي أن تعرف:**

- أساسيات Java: الأصناف، والواجهات، والأنواع العامة (generics)، والمجموعات (collections)، والسجلات (records). يعتمد المشروع على Java 17 بوصفه الإصدار الأساسي.
- أساسيات Python: الدوال، والوحدات (modules)، وتشغيل نص برمجي (script).
- أساسيات Git: الاستنساخ (clone)، والتفريع (branch)، وتثبيت التغييرات (commit).
- ما هما HTTP وJSON: الطلب، ورمز الحالة، وكائن JSON.

**لا تحتاج إلى معرفة مسبقة بما يلي:**

- تحليلات كرة القدم أو الرؤية الحاسوبية؛ إذ تعمل نواة Java والواجهة الأمامية على أرقام بالمتر، ويشرح الدليل كل مصطلح عند ظهوره.
- إطار Spring أو مكتبة JavaFX مسبقاً؛ فالدليل يوجّهك إلى الأسطر المعنية وإلى التوثيق الرسمي.
- تعلّم الآلة؛ إذ يُعرض خط معالجة الرؤية الحاسوبية (CV pipeline) هنا بوصفه مُنتِجاً لملفات JSON، ويمكنك دراسة بقية المشروع دون تشغيله.

**الأدوات:** JDK 17 وMaven 3.9 وGit وPython 3.12. تُستخدم Python في [الخطوة 1](#الخطوة-1-عقد-tracking-json-v1)، و[الخطوة 4](#الخطوة-4-أول-مقياس-وقاعدة-الاستمرارية)، و[الخطوة 9](#الخطوة-9-الاختبارات-والتكامل-المستمر)، و[الخطوة 11](#الخطوة-11-خط-معالجة-الرؤية-الحاسوبية)، لذا ثبّتها قبل البدء. أما الخطوات التي تفتح نوافذ JavaFX فتتطلب جلسة رسومية.

**طريقة الاستخدام.** اقرأ [الجزء 1](#الجزء-1-أين-تدرس) مرة واحدة، ثم اتّبع خطوات [الجزء 2](#الجزء-2-كيف-تدرس) بالترتيب. تتبع كل خطوة البنية نفسها: هدف، وماذا تقرأ، وماذا تلاحظ، وتمرين، ونقطة تحقق عبارة عن أمر تنفّذه بنفسك. أما الجزء 3 فارجع إليه حين تريد أن تبني.

**قواعد تنفيذ الأوامر:**

- نفّذ كل أمر من المجلد الجذري للمستودع، ما لم يذكر النص السابق للكتلة مجلداً آخر. تستخدم أوامر Maven الخيار ‎`-f` مع مسار ملف `pom.xml`، فلا تحتاج إلى تغيير المجلد.
- تستخدم الأمثلة صياغة PowerShell، وتعرض أمر macOS وLinux عندما يختلف.
- ضع معاملات Maven التي تبدأ بـ ‎`-D` داخل علامتي اقتباس، كما يفعل توثيق المشروع، حتى يمرّرها PowerShell كما هي دون تعديل.
- أمر Python في الأمثلة هو `python`. على Windows، يشغّل الأمر `py -3.12` إصدار Python 3.12 إذا لم يكن `python` متاحاً. أما على macOS وLinux فاستخدم `python3`.
- تستخدم بعض الخطوات طرفيتين (نوافذ أوامر): الطرفية A تُشغّل واجهة برمجة التطبيقات REST (REST API) وتبقى مفتوحة، والطرفية B تُشغّل بقية الأوامر. أوقف واجهة API بالضغط على Ctrl+C عندما تطلب الخطوة ذلك.

يصف هذا الدليل المستودع كما هو عليه الآن. وهو يُحيل إلى توثيق المشروع بدلاً من نسخه، لذا أبقِ [`docs/README.md`](../README.md) (باللغة الإنجليزية) مفتوحاً أثناء القراءة.

---

## الجزء 1: أين تدرس

### الأجزاء الثلاثة

<div dir="rtl">

| الجزء | اللغة | المجلد | الوظيفة |
| --- | --- | --- | --- |
| خط معالجة الرؤية الحاسوبية (CV pipeline) | Python 3.12 | [`cv_pipeline/`](../../cv_pipeline/)‎ | يفحص الفيديو، ويعاير الملعب (التحويل من البكسل إلى المتر)، ويكشف الكائنات في إطار واحد (frame)، ويُصدّر ملف Tracking JSON ويتحقق من صحته. |
| نواة Java (Java core) | Java 17، Spring Boot | [`java_core/`](../../java_core/)‎ | تقرأ ملف Tracking JSON، وتحسب المقاييس، وتقدّمها عبر واجهة برمجة تطبيقات REST؛ ولها أيضاً نقطة دخول عبر سطر الأوامر. |
| الواجهة الأمامية (frontend) | Java 17، JavaFX 21 | [`frontend/`](../../frontend/)‎ | تطبيق سطح مكتب يعمل عميلاً لواجهة REST API: قائمة اللاعبين، والإحصاءات، والـ heatmap، ورفع المباريات. |

</div>

كل جزء يمثّل مشروعاً مستقلاً له نظام بناء خاص به. ولا تشترك هذه الأجزاء إلا في عقد JSON وواجهة HTTP. وتجد سبب هذا القرار مسجّلاً في [قرار معمارية الواجهة الأمامية](../README.md#frontend-architecture-decision-ta-87) (قسم بالإنجليزية).

### كيف تتدفق البيانات

```mermaid
flowchart LR
    V["فيديو"] --> CV["cv_pipeline (Python)<br/>المعايرة والكشف في إطار واحد"]
    CV -. "رصدات معدة يدوياً بالمتر" .-> OBS["الرصدات"]
    OBS --> EXP["exporter.py<br/>validate_output.py"]
    EXP --> J["Tracking JSON v1"]
    J --> P["JsonFrameParser"]
    subgraph core ["java_core"]
        P --> F["قائمة<br/>FrameData"]
        F --> A["AnalyticsService<br/>واستراتيجيات الحساب"]
        A --> C["AnalyticsController (REST)"]
    end
    C -->|"HTTP + JSON"| UI["frontend (JavaFX)"]
    UI -->|"رفع<br/>(multipart)"| C
```

المسار من الفيديو إلى JSON مؤتمت جزئياً فقط في الوقت الحالي، ويشير السهم المتقطع في المخطط إلى الخطوة اليدوية. يستطيع خط معالجة الرؤية الحاسوبية معايرة الملعب وكشف الكائنات في إطار واحد، كما يستطيع تصدير ملف JSON والتحقق من صحته، ولكن انطلاقاً من رصدات (observations) تعدّها أنت يدوياً. أما التتبّع عبر الإطارات وتصنيف الفرق فلم يُبنَيا بعد (راجع [حدود المشروع](#ما-لا-يفعله-المشروع-بعد)). ويضم المستودع [مباراة عيّنة](../../java_core/src/main/resources/tracking_sample.json) تتيح لك دراسة كل المراحل اللاحقة دون الحاجة إلى أي فيديو. وتجد التدفق التفصيلي في [تدفق البيانات (Data Flow)](../README.md#data-flow) وقسم [المعمارية (Architecture)](../README.md#architecture) (كلاهما بالإنجليزية).

### خريطة نواة Java

توجد الحزم داخل [`java_core/src/main/java/com/taticanalytics/`](../../java_core/src/main/java/com/taticanalytics/)‎. وتُشرح أدوار الحزم في [دليل الأصناف (Class Guide)](../README.md#class-guide) (باللغة الإنجليزية).

<div dir="rtl">

| الحزمة | ابدأ بـ | السبب |
| --- | --- | --- |
| `model` | [`Entity`](../../java_core/src/main/java/com/taticanalytics/model/Entity.java)، [`Player`](../../java_core/src/main/java/com/taticanalytics/model/Player.java)، [`Ball`](../../java_core/src/main/java/com/taticanalytics/model/Ball.java)، [`Referee`](../../java_core/src/main/java/com/taticanalytics/model/Referee.java)، [`FrameData`](../../java_core/src/main/java/com/taticanalytics/model/FrameData.java)، [`GameStatus`](../../java_core/src/main/java/com/taticanalytics/model/GameStatus.java) | مفردات المشروع كله، إضافةً إلى نماذج المخرجات [`PlayerStats`](../../java_core/src/main/java/com/taticanalytics/model/PlayerStats.java) و[`HeatmapGrid`](../../java_core/src/main/java/com/taticanalytics/model/HeatmapGrid.java) و[`TrackedEntitySummary`](../../java_core/src/main/java/com/taticanalytics/model/TrackedEntitySummary.java). |
| `io` و`io.dto` | [`JsonFrameParser`](../../java_core/src/main/java/com/taticanalytics/io/JsonFrameParser.java)، [`TrackingFileDTO`](../../java_core/src/main/java/com/taticanalytics/io/dto/TrackingFileDTO.java)، [`FrameDataDTO`](../../java_core/src/main/java/com/taticanalytics/io/dto/FrameDataDTO.java)، [`EntityDTO`](../../java_core/src/main/java/com/taticanalytics/io/dto/EntityDTO.java)، [`InvalidTrackingDataException`](../../java_core/src/main/java/com/taticanalytics/io/InvalidTrackingDataException.java) | القارئ الوحيد لملفات Tracking JSON، ويُستخدم في تطبيق سطر الأوامر وفي واجهة API. ويضم أيضاً [`GameStatusClassifier`](../../java_core/src/main/java/com/taticanalytics/io/GameStatusClassifier.java) و[`ExportService`](../../java_core/src/main/java/com/taticanalytics/io/ExportService.java). |
| `validation` | [`CoordinateValidator`](../../java_core/src/main/java/com/taticanalytics/validation/CoordinateValidator.java)، [`CoordinateSanitizer`](../../java_core/src/main/java/com/taticanalytics/validation/CoordinateSanitizer.java)، [`FrameIntegrityChecker`](../../java_core/src/main/java/com/taticanalytics/validation/FrameIntegrityChecker.java)، [`CoordinateStatus`](../../java_core/src/main/java/com/taticanalytics/validation/CoordinateStatus.java) | ما تفعله النواة بالمدخلات غير السليمة: الإبقاء عليها، أو تقييدها ضمن الحدود (clamp)، أو استبعادها. |
| `service` | [`AnalyticsService`](../../java_core/src/main/java/com/taticanalytics/service/AnalyticsService.java)، [`MatchStore`](../../java_core/src/main/java/com/taticanalytics/service/MatchStore.java) | واجهة Facade (صنف يقدّم واجهة مبسّطة تخفي وراءها عدة مكوّنات) يستدعيها تطبيق سطر الأوامر وواجهة API، ومخزن المباريات في الذاكرة. |
| `service.strategy` | [`MetricCalculationStrategy`](../../java_core/src/main/java/com/taticanalytics/service/strategy/MetricCalculationStrategy.java)، [`MetricParams`](../../java_core/src/main/java/com/taticanalytics/service/strategy/MetricParams.java)، [`DistanceSpeedStrategy`](../../java_core/src/main/java/com/taticanalytics/service/strategy/DistanceSpeedStrategy.java)، [`PossessionStrategy`](../../java_core/src/main/java/com/taticanalytics/service/strategy/PossessionStrategy.java)، [`HeatmapStrategy`](../../java_core/src/main/java/com/taticanalytics/service/strategy/HeatmapStrategy.java) | خوارزميات حساب المقاييس وفق نمط Strategy (نمط تصميم يضع خوارزميات قابلة للتبديل خلف واجهة واحدة). |
| `service.event` | [`PossessionObserver`](../../java_core/src/main/java/com/taticanalytics/service/event/PossessionObserver.java)، [`PossessionChangeEvent`](../../java_core/src/main/java/com/taticanalytics/service/event/PossessionChangeEvent.java)، [`PossessionTimelineObserver`](../../java_core/src/main/java/com/taticanalytics/service/event/PossessionTimelineObserver.java) | نمط Observer (نمط تصميم يُشعر فيه الكائن المشتركين عند وقوع الأحداث). |
| `controller` و`config` و`exception` | [`AnalyticsController`](../../java_core/src/main/java/com/taticanalytics/controller/AnalyticsController.java)، [`WebConfig`](../../java_core/src/main/java/com/taticanalytics/config/WebConfig.java)، [`GlobalExceptionHandler`](../../java_core/src/main/java/com/taticanalytics/exception/GlobalExceptionHandler.java) | طبقة HTTP، وقاعدة CORS (قاعدة المتصفح التي تحدّد الصفحات المسموح لها باستدعاء واجهة API من أصل مختلف)، واستجابات الأخطاء. |
| `util` | [`MatchConstants`](../../java_core/src/main/java/com/taticanalytics/util/MatchConstants.java)، [`LogSanitizer`](../../java_core/src/main/java/com/taticanalytics/util/LogSanitizer.java) | أبعاد الملعب والعتبات في مكان واحد، وتسجيل النصوص غير الموثوقة بأمان في السجلات. |
| الجذر (root) | [`Main`](../../java_core/src/main/java/com/taticanalytics/Main.java)، [`Application`](../../java_core/src/main/java/com/taticanalytics/Application.java) | نقطة دخول تطبيق سطر الأوامر ونقطة دخول Spring Boot. |

</div>

تعكس الاختبارات هذه الحزم نفسها داخل [`java_core/src/test/java/com/taticanalytics/`](../../java_core/src/test/java/com/taticanalytics/)‎.

### خريطة الواجهة الأمامية

توجد الحزم داخل [`frontend/src/main/java/com/taticanalytics/frontend/`](../../frontend/src/main/java/com/taticanalytics/frontend/)‎. إن [ملف README للواجهة الأمامية](../../frontend/README.md) مكتوب بالبرتغالية، وهذا الجدول يقدّم ملخصه بالعربية.

<div dir="rtl">

| الحزمة | ابدأ بـ | السبب |
| --- | --- | --- |
| `app` | [`TaticAnalyticsApplication`](../../frontend/src/main/java/com/taticanalytics/frontend/app/TaticAnalyticsApplication.java)، [`SceneManager`](../../frontend/src/main/java/com/taticanalytics/frontend/app/SceneManager.java) | نقطة دخول JavaFX، والكائن الذي يبدّل شاشات FXML ويملك عميل HTTP المشترك. |
| `client` | [`AnalyticsApiClient`](../../frontend/src/main/java/com/taticanalytics/frontend/client/AnalyticsApiClient.java)، [`AnalyticsApiConfig`](../../frontend/src/main/java/com/taticanalytics/frontend/client/AnalyticsApiConfig.java)، [`ApiClientException`](../../frontend/src/main/java/com/taticanalytics/frontend/client/ApiClientException.java)، [`ApiErrorTranslator`](../../frontend/src/main/java/com/taticanalytics/frontend/client/ApiErrorTranslator.java) | عميل HTTP وإعداداته، وكيفية تحويل الإخفاقات إلى رسائل للمستخدم. |
| `client` (الرفع) | [`MatchUploadBody`](../../frontend/src/main/java/com/taticanalytics/frontend/client/MatchUploadBody.java)، [`TrackingFileValidator`](../../frontend/src/main/java/com/taticanalytics/frontend/client/TrackingFileValidator.java)، [`UploadProgress`](../../frontend/src/main/java/com/taticanalytics/frontend/client/UploadProgress.java)، [`UploadValidationException`](../../frontend/src/main/java/com/taticanalytics/frontend/client/UploadValidationException.java) | بث الملف مع عرض التقدّم، والتحقق منه محلياً قبل إرساله. |
| `concurrent` | [`ApiTasks`](../../frontend/src/main/java/com/taticanalytics/frontend/concurrent/ApiTasks.java) | ينفّذ استدعاءات HTTP الحاجزة خارج خيط JavaFX ويعيد النتائج إليه. |
| `controller` | [`HomeController`](../../frontend/src/main/java/com/taticanalytics/frontend/controller/HomeController.java)، [`PlayerAnalysisController`](../../frontend/src/main/java/com/taticanalytics/frontend/controller/PlayerAnalysisController.java)، [`PlayerStatsController`](../../frontend/src/main/java/com/taticanalytics/frontend/controller/PlayerStatsController.java)، [`MatchUploadController`](../../frontend/src/main/java/com/taticanalytics/frontend/controller/MatchUploadController.java) | متحكّم (controller) واحد لكل شاشة أو لوحة. |
| `component` | [`DataStateView`](../../frontend/src/main/java/com/taticanalytics/frontend/component/DataStateView.java)، [`FieldCanvas`](../../frontend/src/main/java/com/taticanalytics/frontend/component/FieldCanvas.java)، [`FieldTransform`](../../frontend/src/main/java/com/taticanalytics/frontend/component/FieldTransform.java)، [`PlayerHeatmapView`](../../frontend/src/main/java/com/taticanalytics/frontend/component/PlayerHeatmapView.java) | حالات التحميل والمحتوى والفراغ والخطأ، ورسم الملعب، والتحويل من المتر إلى البكسل. |
| `model` | [`PlayerStats`](../../frontend/src/main/java/com/taticanalytics/frontend/model/PlayerStats.java)، [`HeatmapGrid`](../../frontend/src/main/java/com/taticanalytics/frontend/model/HeatmapGrid.java) | النسخ الخاصة بالواجهة الأمامية من أشكال استجابات واجهة API. |
| `ranking` | [`DistanceRanking`](../../frontend/src/main/java/com/taticanalytics/frontend/ranking/DistanceRanking.java)، [`RankingLoader`](../../frontend/src/main/java/com/taticanalytics/frontend/ranking/RankingLoader.java) | لوحة قابلة لإعادة الاستخدام غير موصولة بالتنقّل بعد. |

</div>

الشاشات عبارة عن ملفات FXML داخل [`frontend/src/main/resources/fxml/`](../../frontend/src/main/resources/fxml/)‎، مثل [`home.fxml`](../../frontend/src/main/resources/fxml/home.fxml) و[`match-upload.fxml`](../../frontend/src/main/resources/fxml/match-upload.fxml). وتُعرض النصوص الظاهرة للمستخدم بالبرتغالية (البرازيل).

### خريطة خط معالجة الرؤية الحاسوبية

توجد ملفات الشيفرة المصدرية داخل [`cv_pipeline/src/`](../../cv_pipeline/src/)‎. و[ملف README لخط معالجة الرؤية الحاسوبية](../../cv_pipeline/README.md) مكتوب بالبرتغالية.

<div dir="rtl">

| الملف | الدور |
| --- | --- |
| [`main.py`](../../cv_pipeline/src/main.py) | يفحص ملف فيديو وبياناته الوصفية. |
| [`field_model.py`](../../cv_pipeline/src/field_model.py)، [`calibration.py`](../../cv_pipeline/src/calibration.py)، [`calibrate_click.py`](../../cv_pipeline/src/calibrate_click.py) | نموذج الملعب ذو النقاط المرجعية المسمّاة، وتحويل البكسل إلى المتر، وأداة النقر التي تبنيه. |
| [`detect_frame.py`](../../cv_pipeline/src/detect_frame.py)، [`compare_models.py`](../../cv_pipeline/src/compare_models.py) | كشف الكائنات في إطار واحد، ومقارنة نماذج الكشف. |
| [`exporter.py`](../../cv_pipeline/src/exporter.py) | يكتب ملف Tracking JSON، ويمثّل الحدّ الفاصل مع نواة Java. |
| [`validate_output.py`](../../cv_pipeline/src/validate_output.py) | يتحقق من ملف JSON مقابل جهة المُنتِج في العقد. |

</div>

توجد الاختبارات داخل [`cv_pipeline/tests/`](../../cv_pipeline/tests/)‎.

### أين يوجد كل موضوع في docs/README.md

تشير الروابط في هذا الجدول إلى أقسام باللغة الإنجليزية داخل `docs/README.md`.

<div dir="rtl">

| الموضوع | القسم (بالإنجليزية) |
| --- | --- |
| تنسيق ملف الإدخال | [Tracking JSON v1 contract](../README.md#tracking-json-v1-contract) |
| الأمتار لا البكسلات | [Coordinate units](../README.md#coordinate-units-ta-43) |
| ما يقبله القارئ وما يقيّده وما يستبعده | [Validation on load](../README.md#validation-on-load-ta-76) |
| أي أزواج الإطارات تُحتسب في المجاميع | [Frame continuity rule](../README.md#frame-continuity-rule) |
| اللعب الجاري وتوقف اللعب (الكرة خارج اللعب) | [Game status inference](../README.md#game-status-inference-ta-84) |
| نمطا Strategy وObserver مع المخططات | [Strategy](../README.md#design-pattern-strategy-ta-77)، [Observer](../README.md#observer-pattern-ta-78) |
| أنماط أخرى | [DTO](../README.md#data-transfer-object-dto) (كائن نقل البيانات)، [informal factory](../README.md#entity-selection-informal-factory)، [immutable objects](../README.md#immutable-objects)، [dependency injection](../README.md#dependency-injection)، [centralized error handling](../README.md#centralized-error-handling) |
| أصناف المجال | [Domain Model](../README.md#domain-model) و[`FrameData`](../README.md#framedata) |
| نقاط النهاية (endpoints) والمعاملات وجدول الأخطاء | [REST API](../README.md#rest-api) |
| تخزين الملفات المرفوعة والتزامن | [`MatchStore`](../README.md#matchstore-ta-81) و[Observing possession](../README.md#observing-possession-ta-83) |
| الأوامر والاختبارات | [Running the Project](../README.md#running-the-project) و[Tests](../README.md#tests) |
| صيغ حساب المقاييس | [Algorithms / Implementation Notes](../README.md#algorithms--implementation-notes) |
| الحدود المعروفة | [Current Limitations](../README.md#current-limitations) |

</div>

---

## الجزء 2: كيف تدرس

تقدّم في الخطوات بالترتيب، ولا تتجاوز نقاط التحقق لأنها ما يُثبت فهمك لكل خطوة. وإذا فشل أحد الأوامر، فاقرأ رسالة الفشل قبل تغيير أي شيء؛ لأن عدة اختبارات تطبع القاعدة التي جرى خرقها.

### الخطوة 0: تشغيل المشروع

**الهدف:** رؤية نواة Java وهي تعمل قبل قراءة شيفرتها.

**اقرأ:** قسمي Getting Started وUsage في [ملف README للمشروع](../../README.md)، وقسم [Running the Project](../README.md#running-the-project) (بالإنجليزية).

**لاحظ:** تعرض مخرجات سطر الأوامر الإطارات، وإحصاءات كل لاعب، ومجاميع الاستحواذ، والخط الزمني للاستحواذ. وتقدّم واجهة API المحرّك نفسه عبر HTTP.

**التمرين:** شغّل تطبيق سطر الأوامر، ثم شغّل واجهة API واطلب إحصاءات أحد اللاعبين. لتشغيل تطبيق سطر الأوامر من المجلد الجذري للمستودع:

```powershell
mvn -f java_core/pom.xml test
mvn -f java_core/pom.xml compile exec:java "-Dexec.mainClass=com.taticanalytics.Main"
```

بعد ذلك، شغّل واجهة API في الطرفية A واتركها تعمل:

```powershell
mvn -f java_core/pom.xml spring-boot:run "-Dspring-boot.run.arguments=--server.address=127.0.0.1 --server.port=18081"
```

افتح الطرفية B في المجلد الجذري للمستودع واستعلم من واجهة API. استخدم `curl.exe` في PowerShell لأن `curl` وحدها اسم مستعار لأمر آخر هناك، بينما تستخدم `curl` على macOS وLinux:

```powershell
curl.exe http://127.0.0.1:18081/api/v1/analytics/player/7/stats
```

أبقِ الطرفية A مفتوحة للخطوات التالية، وأوقفها بالضغط على Ctrl+C في نهاية [الخطوة 8](#الخطوة-8-عمليات-الرفع-والتزامن-والمباريات-المجمدة)، أو قبل ذلك إذا طلبت إحدى الخطوات إعادة تشغيلها.

**نقطة التحقق:** ينتهي الأمر `mvn test` بعبارة `BUILD SUCCESS`، ويعيد الطلب كائن JSON يحتوي على الحقول `totalDistance` (بالمتر)، و`maxSpeed` (بالمتر في الثانية)، و`maxSpeedKmh`، وهي حقول الصنف [`PlayerStats`](../../java_core/src/main/java/com/taticanalytics/model/PlayerStats.java). وللاعب رقم 7 في العيّنة، تبلغ قيمة `totalDistance` نحو `1.993929`.

### الخطوة 1: عقد Tracking JSON v1

**الهدف:** إتقان تنسيق الإدخال بالقدر الكافي لكتابة ملف سليم يدوياً.

**اقرأ:** قسم [Tracking JSON v1 contract](../README.md#tracking-json-v1-contract) في `docs/README.md`، وقسم [اتفاقية التنسيق والثغرات المفتوحة](../reference/tracking-json-v1.md#tracking-json-v1-contract) الأوسع في ملف README الجذري (كلاهما بالإنجليزية)، والملف المرفق [`tracking_sample.json`](../../java_core/src/main/resources/tracking_sample.json).

**لاحظ:**

- تُقاس الإحداثيات بالأمتار على ملعب أبعاده 105 × 68 م، بحيث تكون نقطة الأصل في الزاوية العلوية اليسرى ويتزايد المحور `y` نحو الأسفل.
- يبدأ `frame_id` من 1 دون فجوات، وتُحسب قيمة `timestamp` بالثواني وفق الصيغة `round(frame_id / frame_rate, 3)`.
- معرّف الكرة هو 0، وتبدأ معرّفات اللاعبين من 1، ومعرّفات الحكّام من 1000، وتكون قيمة `team_id` هي 1 أو 2 للاعبين و`null` لغيرهم.
- قاعدة التنسيق: أي كيان غير مرئي يُحذَف من الإطار؛ ولا يجوز للمُنتِج تكرار موضعه أو استكماله بالتقريب (interpolate). ويصدر متحقّق Python تحذيراً، لا خطأً، عندما يكرّر كيانٌ موضعه السابق في إطارات متتالية.

**التمرين:** اصنع نسخة من ملف العيّنة تحتوي على قيمة `x` بمقياس البكسل، ثم شغّل متحقّق Python على الملفين. احفظ أولاً النص البرمجي التالي باسم `edit_sample.py` في مجلد مؤقت خارج المستودع؛ إذ ستستخدمه أيضاً في [الخطوة 4](#الخطوة-4-أول-مقياس-وقاعدة-الاستمرارية).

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

يكتب هذا النص البرمجي الملف بترميز UTF-8 دون علامة ترتيب البايت (BOM)، وهو ما يشترطه المتحقّق. بعد ذلك نفّذ الأوامر التالية من المجلد الجذري للمستودع. على PowerShell:

```powershell
$work = Join-Path ([System.IO.Path]::GetTempPath()) "tatic-study"
New-Item -ItemType Directory -Force $work | Out-Null
# Save edit_sample.py in $work, then:
python "$work/edit_sample.py" pixel java_core/src/main/resources/tracking_sample.json "$work/pixel.json"
python cv_pipeline/src/validate_output.py java_core/src/main/resources/tracking_sample.json
python cv_pipeline/src/validate_output.py "$work/pixel.json"
```

على macOS وLinux، استخدم `python3`:

```bash
work="${TMPDIR:-/tmp}/tatic-study"
mkdir -p "$work"
# Save edit_sample.py in "$work", then:
python3 "$work/edit_sample.py" pixel java_core/src/main/resources/tracking_sample.json "$work/pixel.json"
python3 cv_pipeline/src/validate_output.py java_core/src/main/resources/tracking_sample.json
python3 cv_pipeline/src/validate_output.py "$work/pixel.json"
```

**نقطة التحقق:** يطبع ملف العيّنة `Tracking JSON validation: VALID` (مع تحذير واحد من نوع `quality.repeated_position`) ويخرج برمز الخروج `0`. أما نسختك المعدّلة فتطبع `Tracking JSON validation: INVALID` وتُبلّغ عن `entity.x_bounds` وتخرج برمز الخروج `1`. يمكنك قراءة رمز الخروج عبر ‎`$LASTEXITCODE` في PowerShell أو ‎`$?`‎ في macOS وLinux. اقرأ الآن سبب اختلاف سلوك جانب Java مع الملف نفسه في [الخطوة 3](#الخطوة-3-تحميل-المدخلات-والتحقق-من-صحتها).

### الخطوة 2: نموذج المجال وعدم القابلية للتغيير

**الهدف:** فهم الأصناف التي تتناقلها بقية أصناف المشروع فيما بينها.

**اقرأ:** قسم [Domain Model](../README.md#domain-model) (بالإنجليزية)، ثم [`Entity`](../../java_core/src/main/java/com/taticanalytics/model/Entity.java)، و[`Player`](../../java_core/src/main/java/com/taticanalytics/model/Player.java)، و[`FrameData`](../../java_core/src/main/java/com/taticanalytics/model/FrameData.java)، و[`HeatmapGrid`](../../java_core/src/main/java/com/taticanalytics/model/HeatmapGrid.java). بعد ذلك اقرأ [Immutable objects](../README.md#immutable-objects) وملاحظات [`FrameData`](../README.md#framedata) (كلاهما بالإنجليزية).

**لاحظ:**

- يُعدّ الصنف `Entity` مجرّداً (abstract)، وترث منه الأصناف `Player` و`Ball` و`Referee`.
- يُبنى كائن `FrameData` أولاً، ثم يُجمَّد باستدعاء `freeze()`‎. بعد ذلك، تُطلق دوال التعديل (setters) في `FrameData` و`Entity` و`Player` الاستثناء `UnsupportedOperationException`. ولا يقوم التجميد بمزامنة خيوط التنفيذ (threads) تلقائياً؛ بل يجب أيضاً نشر الإطار إلى الخيوط الأخرى بطريقة آمنة، كما يفعل `MatchStore` في [الخطوة 8](#الخطوة-8-عمليات-الرفع-والتزامن-والمباريات-المجمدة).
- تُرجع الدالة `getEntities()`‎ عرضاً للقراءة فقط، وتُرجع الدالة `HeatmapGrid.getGrid()`‎ نسخة عميقة.
- ليست عدم القابلية للتغيير شاملة؛ فالنموذج يضم دوال تعديل تُستخدم أثناء بناء الإطار.

**التمرين:** اكتب اختباراً مؤقتاً واحفظه في المسار `java_core/src/test/java/com/taticanalytics/Step2ExerciseTest.java`. يبني الاختبار كائن `FrameData`، ويضيف إليه `Player`، ثم يستدعي `freeze()`‎، ويتحقق من فشل `setX`.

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

النتيجة المتوقعة هي تنفيذ اختبار واحد وظهور `BUILD SUCCESS`. احذف الملف عند الانتهاء لأنه ليس جزءاً من المشروع، ثم دوّن أيّ الأصناف في حزمة `model` غير قابل للتغيير وأيّها قابل للتغيير.

**نقطة التحقق:**

```powershell
mvn -f java_core/pom.xml "-Dtest=FrameDataTest,HeatmapGridTest" test
```

ينجح كلا الصنفين، وينبغي أن تستطيع شرح سبب نسخ `getGrid()`‎ لكل صف على حدة بدلاً من استدعاء `clone()`‎ على المصفوفة الخارجية.

### الخطوة 3: تحميل المدخلات والتحقق من صحتها

**الهدف:** فهم كيفية تحوّل ملف JSON غير موثوق إلى كائنات مجال موثوقة.

**اقرأ:** [`JsonFrameParser`](../../java_core/src/main/java/com/taticanalytics/io/JsonFrameParser.java) مع السجلات الثلاثة في [`io/dto`](../../java_core/src/main/java/com/taticanalytics/io/dto/)، ثم [`CoordinateValidator`](../../java_core/src/main/java/com/taticanalytics/validation/CoordinateValidator.java)، و[`CoordinateSanitizer`](../../java_core/src/main/java/com/taticanalytics/validation/CoordinateSanitizer.java)، و[`FrameIntegrityChecker`](../../java_core/src/main/java/com/taticanalytics/validation/FrameIntegrityChecker.java)، و[`MatchConstants`](../../java_core/src/main/java/com/taticanalytics/util/MatchConstants.java). ويوجد التوثيق في [Validation on load](../README.md#validation-on-load-ta-76)، و[DTO](../README.md#data-transfer-object-dto)، و[informal factory](../README.md#entity-selection-informal-factory) (أقسام بالإنجليزية).

**لاحظ:**

- تستخدم كائنات DTO (كائنات نقل البيانات) الأنواع المغلّفة (wrapper types) مثل `Integer` و`Double`، بحيث تكون القيمة المفقودة `null` ولا تتحول بصمت إلى صفر.
- توجد ثلاث نتائج ممكنة لكل موضع: الإبقاء عليه، أو تقييده ضمن الحدود (بما لا يتجاوز 2 م خارج الملعب)، أو استبعاد الكيان (إذا كان أبعد من ذلك). أما غياب حقل يفرضه قارئ Java فيؤدي إلى رفض الملف بأكمله.
- يشترط قارئ Java أقل مما يشترطه عقد المُنتِج. فعلى سبيل المثال، يُعدّ الحقلان `match_info` و`entities` إلزاميين في العقد وفي متحقّق Python، لكن قارئ Java يقبل ملفاً يغيبان عنه. وهذه مرونة محفوظة للتوافق مع الملفات القديمة، وليست قاعدة يُنصح بتقليدها.
- يحتفظ كل من `CoordinateSanitizer` و`FrameIntegrityChecker` بعدّادات حالة داخلية، لذا يُنشئ المحلّل (parser) نسخاً جديدة منهما عند كل عملية تحليل، ولا يُدار أي منهما بوصفه bean (كائن يُنشئه Spring ويربطه تلقائياً).
- يتساهل قارئ Java أكثر من متحقّق Python عن قصد؛ وتجد القائمة تحت [Preserved legacy tolerances](../README.md#validation-on-load-ta-76) (بالإنجليزية).

**التمرين:** ابحث عن جملة `switch` داخل الدالة `mapEntity`. توقّع ما يحدث لكيان يحمل ‎`"type": "coach"`‎، ثم تأكّد من توقعك في [`JsonFrameParserTest`](../../java_core/src/test/java/com/taticanalytics/io/JsonFrameParserTest.java).

**نقطة التحقق:**

```powershell
mvn -f java_core/pom.xml "-Dtest=JsonFrameParserTest,CoordinateValidatorTest,CoordinateSanitizerTest,FrameIntegrityCheckerTest" test
```

### الخطوة 4: أول مقياس وقاعدة الاستمرارية

**الهدف:** قراءة خوارزمية كاملة واحدة، وتعلّم القاعدة التي تشترك فيها جميع المقاييس.

**اقرأ:** [`DistanceSpeedStrategy`](../../java_core/src/main/java/com/taticanalytics/service/strategy/DistanceSpeedStrategy.java)، ثم [Frame continuity rule](../README.md#frame-continuity-rule)، و[Distance](../README.md#distance)، و[Speed](../README.md#speed) (أقسام بالإنجليزية). وللجزء المتعلق بحالة اللعب الجاري، اقرأ [`GameStatusClassifier`](../../java_core/src/main/java/com/taticanalytics/io/GameStatusClassifier.java) وقسم [Game status inference](../README.md#game-status-inference-ta-84) (بالإنجليزية). والاستنتاج معطّل افتراضياً.

**لاحظ:**

- المسافة هي مجموع خطوات الخط المستقيم بين الإطارات المتتالية. ولا تُحتسَب الخطوة إلا إذا كان معرّفا الإطارين متتاليين، وكان كلا الإطارين في حالة `IN_PLAY`، وكان اللاعب موجوداً في كليهما. المسافة تقريبية: قبل جمع الخطوات يُحسب لكل موضع متوسطه مع المواضع المجاورة حتى 0.1 ث قبله وبعده، لتقليل ضجيج التتبّع. ولا يتجاوز هذا التنعيم أي فجوة أو توقّف في اللعب، ولا تستخدمه السرعة.
- لكل إطار بداية، تنتهي نافذة السرعة عند أول إطار يبلغ فيه الزمن المنقضي 0.5 ثانية، مع سماحية قدرها 1 ملّي ثانية لتقريب الطوابع الزمنية. يجب أن يظهر اللاعب في كل إطار داخل النافذة، وأن تكون معرّفات الإطارات متتالية، وأن تكون كلها في حالة `IN_PLAY`. اقسم الإزاحة في خط مستقيم بين طرفَي النافذة على الزمن المنقضي فعلياً. السرعة القصوى هي أكبر هذه القيم، وتكون `null` إذا لم تستوفِ أي نافذة الشروط.
- تعتمد المطابقة على `instanceof Player`، بحيث لا يُحتسَب أبداً حكمٌ أو الكرة بالمعرّف نفسه على أنه لاعب (راجع [entity matching](../README.md#entity-matching-ta-107) بالإنجليزية).

**التمرين:** أزِل اللاعب رقم 7 من الإطار 14 في نسخة من ملف العيّنة، وتوقّع المسافة الإجمالية الجديدة قبل تشغيل أي شيء. يبقى الإطار موجوداً في الملف، ويغيب اللاعب وحده؛ وبالتالي لا تعود الخطوتان من الإطار 13 إلى 14 ومن 14 إلى 15 تُحتسَبان، ولا يُربط الإطار 13 مباشرةً بالإطار 15. استخدم `edit_sample.py` من [الخطوة 1](#الخطوة-1-عقد-tracking-json-v1) وواجهة API من [الخطوة 0](#الخطوة-0-تشغيل-المشروع) (الطرفية A). في الطرفية B على PowerShell:

```powershell
$work = Join-Path ([System.IO.Path]::GetTempPath()) "tatic-study"
$api = "http://127.0.0.1:18081/api/v1/analytics"
python "$work/edit_sample.py" gap java_core/src/main/resources/tracking_sample.json "$work/gap.json"
$gapMatch = (curl.exe --fail-with-body -sS -F "file=@$work/gap.json" "$api/matches" | ConvertFrom-Json).matchId
curl.exe "$api/player/7/stats?matchId=$gapMatch"
```

على macOS وLinux:

```bash
work="${TMPDIR:-/tmp}/tatic-study"
api=http://127.0.0.1:18081/api/v1/analytics
python3 "$work/edit_sample.py" gap java_core/src/main/resources/tracking_sample.json "$work/gap.json"
match_id=$(curl --fail-with-body -sS -F "file=@$work/gap.json" "$api/matches" | sed -E 's/.*"matchId":"([^"]+)".*/\1/')
curl "$api/player/7/stats?matchId=$match_id"
```

تبلغ القيمة المتوقعة لـ `totalDistance` نحو `1.923502` مقارنةً بـ `1.993929` للعيّنة الكاملة، والفرق الذي يقارب `0.070427` م ناتج عن الخطوتين المحذوفتين وعن التنعيم الذي يتوقف الآن عند الفجوة، وتنخفض `maxSpeed` من نحو 2.705 إلى 0.715 م/ث لأن الفجوة تقطع نوافذ نصف الثانية. وتفحص حالة الاختبار الموجودة `shouldIgnoreDistanceCalculationWhenFrameGapIsGreaterThanOne` في [`AnalyticsServiceTest`](../../java_core/src/test/java/com/taticanalytics/service/AnalyticsServiceTest.java) الجانب الآخر من القاعدة، وهو غياب أحد معرّفات الإطارات.

**نقطة التحقق:**

```powershell
mvn -f java_core/pom.xml "-Dtest=AnalyticsServiceTest,GameStatusClassifierTest" test
```

### الخطوة 5: نمط Strategy

**الهدف:** فهم سبب فصل الخوارزميات في أصناف مستقلة خلف واجهة واحدة.

**اقرأ:** قسم [Strategy](../README.md#design-pattern-strategy-ta-77) (بالإنجليزية) ومخططه، ثم اقرأ [`MetricCalculationStrategy`](../../java_core/src/main/java/com/taticanalytics/service/strategy/MetricCalculationStrategy.java)، و[`MetricParams`](../../java_core/src/main/java/com/taticanalytics/service/strategy/MetricParams.java)، و[`PossessionStrategy`](../../java_core/src/main/java/com/taticanalytics/service/strategy/PossessionStrategy.java)، وبانيات (constructors) الصنف [`AnalyticsService`](../../java_core/src/main/java/com/taticanalytics/service/AnalyticsService.java).

**لاحظ:**

- تُرجع واجهة واحدة ذات نوع عام (generic) ثلاثة أنواع مختلفة من النتائج: `PlayerStats`، وخريطة (Map) للثواني، و`HeatmapGrid`.
- تشترك الدالتان `PossessionStrategy.perPlayer()`‎ و`perTeam()`‎ في خوارزمية واحدة، ولا تختلفان إلا في الدالة التي تختار المفتاح.
- يمثّل `MetricParams` سجلاً (record) مزوّداً بدوال مصنع ساكنة (`forPlayer` و`forPossession` و`forHeatmap`) حتى لا يخلط المستدعون بين المعاملات الموضعية.
- يذكر التوثيق التكاليف المقابلة: أنواع أكثر للتنقّل بينها، كما يتيح `MetricParams` جميع الحقول لكل خوارزمية.

**التمرين:** اكتب استراتيجية جديدة تعدّ الإطارات التي يظهر فيها لاعب معيّن دون تعديل `AnalyticsService`. احفظ هذا الاختبار المؤقت باسم `java_core/src/test/java/com/taticanalytics/Step5ExerciseTest.java`. يتضمن الملف أحد التنفيذات الممكنة؛ اكتب تنفيذك أولاً ثم قارن بينهما.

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

النتيجة المتوقعة هي تشغيل اختبار واحد وظهور `BUILD SUCCESS`: يظهر اللاعب 7 في جميع الإطارات الـ 30 في العيّنة. احذف الملف عند الانتهاء، ثم أعدّ قائمة بما تحتاج إلى تعديله لإتاحة هذه الاستراتيجية عبر الخدمة، واحسب عدد الملفات التي ستعدّلها.

**نقطة التحقق:**

```powershell
mvn -f java_core/pom.xml "-Dtest=AnalyticsServiceTest,AnalyticsServiceHeatmapTest" test
```

لا تحمّل هذه الاختبارات القائمة استراتيجيتك الجديدة، بل تُثبت أن الخدمة ما زالت تعمل مع الاستراتيجيات الموجودة فيها.

### الخطوة 6: نمط Observer

**الهدف:** معرفة كيف يمكن لعملية حسابية أن تنشر أحداثاً دون تغيير نوع القيمة التي تُرجعها.

**اقرأ:** قسم [Observer](../README.md#observer-pattern-ta-78) وقسم [Observing possession](../README.md#observing-possession-ta-83) (كلاهما بالإنجليزية). ثم اقرأ [`PossessionObserver`](../../java_core/src/main/java/com/taticanalytics/service/event/PossessionObserver.java)، و[`PossessionChangeEvent`](../../java_core/src/main/java/com/taticanalytics/service/event/PossessionChangeEvent.java)، و[`PossessionTimelineObserver`](../../java_core/src/main/java/com/taticanalytics/service/event/PossessionTimelineObserver.java)، والمواضع التي تستدعي فيها `PossessionStrategy` المراقبين. وتحقّق من كيفية استخدام [`Main`](../../java_core/src/main/java/com/taticanalytics/Main.java) للخط الزمني.

**لاحظ:**

- تُسلَّم الأحداث بشكل متزامن على الخيط نفسه الذي يُجري الحساب؛ لذا فإن مراقباً بطيئاً أو فاشلاً يبطئ الحساب أو يُوقفه.
- يرى المراقب الممرّر إلى استدعاء واحد ذلك الاستدعاء فقط؛ أما المراقب المسجَّل (subscribed) فيرى كل حساب للاستحواذ لكل لاعب على الاستراتيجية المشتركة، وتؤدي إعادة استخدام خط زمني إلى خلط الحسابات ببعضها.
- ليست المراقبة جزءاً من `MetricCalculationStrategy`، ولذا لا يمكن لاستراتيجية مخصّصة من صنف آخر النشر عبر الخدمة. هذا قيد حقيقي في التصميم، وينص عليه التوثيق صراحةً.

**التمرين:** اكتب مراقباً يعدّ مرات تغيّر الاستحواذ، ومرّره إلى `calculatePossessionTimePerPlayer` على ملف العيّنة. استخدم نصف القطر الافتراضي `MatchConstants.BALL_CONTROL_RADIUS` (2 م)، وهو نفسه الذي يستخدمه `Main`. في العيّنة، وباستخدام مدة التأكيد الافتراضية (0.3 ثانية)، الأحداث الثلاثة هي: يكتسب اللاعب 1 الاستحواذ في الإطار 10، ثم ينقطع الاستحواذ (لا لاعب) في الإطار 15، ثم يكتسبه اللاعب 5 في الإطار 25. يشمل العدد الاكتساب الأول والتحوّل إلى عدم وجود لاعب، بينما قد يعطي نصف قطر مختلف عدداً مختلفاً. احفظ هذا الاختبار المؤقت باسم `java_core/src/test/java/com/taticanalytics/Step6ExerciseTest.java`. اكتب نسختك أولاً ثم قارن.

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

النتيجة المتوقعة للاختبار هي تنفيذ اختبار واحد وظهور `BUILD SUCCESS`. في مخرجات سطر الأوامر، قارن الأحداث الثلاثة في الخط الزمني مع العدد الذي حسبته. احذف ملف الاختبار عند الانتهاء.

**نقطة التحقق:**

```powershell
mvn -f java_core/pom.xml "-Dtest=AnalyticsServicePossessionObserverTest,PossessionTimelineObserverTest" test
```

### الخطوة 7: واجهة برمجة التطبيقات REST وحقن التبعيات ومعالجة الأخطاء

**الهدف:** رؤية المحرّك نفسه خلف طبقة HTTP، وتعلّم كيف يربط Spring الأصناف ببعضها.

**اقرأ:** قسم [REST API](../README.md#rest-api) (نقاط النهاية ونطاقات المعاملات وجدول الأخطاء، بالإنجليزية)، ثم [`AnalyticsController`](../../java_core/src/main/java/com/taticanalytics/controller/AnalyticsController.java)، و[`GlobalExceptionHandler`](../../java_core/src/main/java/com/taticanalytics/exception/GlobalExceptionHandler.java)، و[`WebConfig`](../../java_core/src/main/java/com/taticanalytics/config/WebConfig.java). وتجد الأنماط في [Dependency injection](../README.md#dependency-injection) و[Centralized error handling](../README.md#centralized-error-handling) (بالإنجليزية).

**لاحظ:**

- يتلقّى المتحكّم كلّاً من `AnalyticsService` و`MatchStore` عبر بانيه (constructor). ويمكن للاختبارات تمرير نسخها الخاصة، أو استبدال كائنات bean عبر ‎`@MockBean`.
- يمتلك صنف ‎`@ControllerAdvice` واحد شكل أخطاء JSON (`timestamp` و`status` و`error` و`message`) وقواعد التسجيل في السجلات.
- يُرجع التحقق من معاملات الاستعلام (`radius` و`rows` و`cols` و`fieldWidth` و`fieldHeight`) الرمز `400` مع رسالة تذكر اسم المعامل. وبعض رسائل الخطأ الصادرة عن واجهة API مكتوبة بالبرتغالية.
- يُرجع طلب معرّف لاعب غير موجود الرمز `200` مع أصفار، لا `404` (راجع [قاعدة معرّف اللاعب](../README.md#rest-api) بالإنجليزية)، وعلى الواجهة الأمامية التعامل مع هذه الحالة.
- تُرجع نقطة النهاية `GET /players` قائمة اللاعبين والكرة والحكّام في المباراة، وتحتفظ الواجهة الأمامية فقط بالعناصر التي يكون نوعها (`type`) هو `player`.
- تقتصر قاعدة CORS على أصول صريحة، ولا تحتوي واجهة API على مصادقة؛ لذا اربطها بالعنوان `127.0.0.1` للاستخدام المحلي.

**التمرين:** مع استمرار تشغيل واجهة API (في الطرفية A من [الخطوة 0](#الخطوة-0-تشغيل-المشروع))، نفّذ الطلبات التالية في الطرفية B وطابق كل استجابة مع صفّها في [جدول الأخطاء](../README.md#rest-api) (بالإنجليزية). يضم الجدول عشر حالات؛ تغطي الطلبات الأربعة الأولى أربعاً منها (ثلاث استجابات `400` وواحدة `404`)، أما صفوف الرفع فتُغطّى في الخطوة 8 وفي الاختبارات. ولا يوجد الطلب الخامس في الجدول، إذ يمثّل قاعدة معرّف اللاعب الموصوفة في قسم REST API.

```powershell
curl.exe -i "http://127.0.0.1:18081/api/v1/analytics/possession/teams?radius=50"
curl.exe -i http://127.0.0.1:18081/api/v1/analytics/player/abc/stats
curl.exe -i "http://127.0.0.1:18081/api/v1/analytics/player/7/heatmap?rows=1.5"
curl.exe -i "http://127.0.0.1:18081/api/v1/analytics/players?matchId=unknown"
curl.exe -i http://127.0.0.1:18081/api/v1/analytics/player/9999/stats
```

تُرجع الطلبات الثلاثة الأولى الرمز `400`، والرابع الرمز `404`، والخامس الرمز `200` مع أصفار.

**نقطة التحقق:**

```powershell
mvn -f java_core/pom.xml "-Dtest=AnalyticsControllerTest,AnalyticsEntityListingTest,WebConfigTest" test
```

### الخطوة 8: عمليات الرفع والتزامن والمباريات المجمدة

**الهدف:** فهم كيفية احتفاظ واجهة API بعدة مباريات وتقديمها بأمان لقُرّاء متزامنين.

**اقرأ:** [`MatchStore`](../README.md#matchstore-ta-81) في دليل الأصناف (بالإنجليزية) وفي [`MatchStore.java`](../../java_core/src/main/java/com/taticanalytics/service/MatchStore.java)، ودالة الرفع في `AnalyticsController`، و[ملاحظات التجميد في `FrameData`](../README.md#framedata) (بالإنجليزية).

**لاحظ:**

- يحتفظ المخزن بمباراة العيّنة المرفقة إضافةً إلى أحدث 4 مباريات مرفوعة. وتُزيح كل عملية رفع سليمة جديدة أقدم مباراة مرفوعة، بينما لا تُزيح عملية الرفع المرفوضة أي شيء.
- تُجمَّد الإطارات قبل أن يتمكّن أي قارئ من الوصول إليها، ولذلك تتشارك الطلبات المتزامنة بيانات للقراءة فقط دون الحاجة إلى أقفال (locks) على الإطارات.
- تُنفَّذ عمليات الرفع بالتتابع، بينما تستمر قراءة المباريات المحمّلة سابقاً أثناء عملية رفع بطيئة.
- يستطيع القارئ الذي يملك مسبقاً مرجعاً لمباراة أُزيحت إكمال حسابه.
- يُعدّ التجميد آمناً هنا لأن المحلّل يُنشئ كائنات جديدة عند كل تحميل ولا يحتفظ أي جزء آخر بها، فلا تفاجئ الكائنات المخصّصة للقراءة فقط أي شيفرة أخرى.

**التمرين:** أعد تشغيل واجهة API في الطرفية A (اضغط Ctrl+C ثم نفّذ أمر [الخطوة 0](#الخطوة-0-تشغيل-المشروع))، حتى لا تُحتسب عمليات الرفع من الخطوات السابقة. في الطرفية B، ارفع ملف الاختبار عبر تنسيق multipart (تنسيق جسم طلب HTTP متعدد الأجزاء لرفع الملفات) واستخدم `matchId` المرجَع. ثم ارفع الملف نفسه أربع مرات إضافية (بمجموع خمس عمليات رفع)، واطلب `matchId` الأول مجدداً؛ فسيُرجع `404` لأن عملية الرفع الخامسة أزاحت الأولى. على PowerShell:

```powershell
$api = "http://127.0.0.1:18081/api/v1/analytics"
$upload = curl.exe --fail-with-body -sS -F "file=@java_core/src/test/resources/tracking_upload.json" "$api/matches"
$matchId = ($upload | ConvertFrom-Json).matchId
curl.exe "$api/player/81/stats?matchId=$matchId"
1..4 | ForEach-Object { curl.exe --fail-with-body -sS -F "file=@java_core/src/test/resources/tracking_upload.json" "$api/matches" }
curl.exe -i "$api/player/81/stats?matchId=$matchId"
```

على macOS وLinux:

```bash
api=http://127.0.0.1:18081/api/v1/analytics
match_id=$(curl --fail-with-body -sS -F "file=@java_core/src/test/resources/tracking_upload.json" "$api/matches" | sed -E 's/.*"matchId":"([^"]+)".*/\1/')
curl "$api/player/81/stats?matchId=$match_id"
for i in 1 2 3 4; do curl --fail-with-body -sS -F "file=@java_core/src/test/resources/tracking_upload.json" "$api/matches"; echo; done
curl -i "$api/player/81/stats?matchId=$match_id"
```

يُرجع الاستعلام الأول `totalDistance` بقيمة `1.5` للاعب 81، بينما يُرجع الطلب الأخير `404`. أوقف بعد ذلك واجهة API في الطرفية A بالضغط على Ctrl+C.

**نقطة التحقق:**

```powershell
mvn -f java_core/pom.xml "-Dtest=MatchStoreConcurrencyTest,AnalyticsServiceConcurrencyTest,MatchUploadIntegrationTest" test
```

تُوقف اختبارات التزامن عمليةً واحدة مؤقتاً عند نقطة محدّدة بدلاً من الاعتماد على التوقيت. اقرأ كيف تفعل ذلك، لأنها التقنية التي تجعل اختبارات التزامن قابلة للتكرار.

### الخطوة 9: الاختبارات والتكامل المستمر

**الهدف:** معرفة كيف يثبت المشروع سلوكه، وتشغيل كل ما يشغّله المشروع.

**اقرأ:** قسم [Tests](../README.md#tests) (بالإنجليزية)، وملف سير العمل (workflow) ‎[`.github/workflows/test.yml`](../../.github/workflows/test.yml).

**لاحظ:**

- تبني اختبارات الوحدة الإطارات برمجياً في الشيفرة، وتستخدم اختبارات طبقة الويب ‎`@WebMvcTest` و`MockMvc`، بينما يشغّل `MatchUploadIntegrationTest` الخادم المضمّن على منفذ متاح.
- يعمل التكامل المستمر (CI، حيث تعمل الاختبارات تلقائياً عند كل pull request أو طلب دمج) على طلبات الدمج الموجّهة إلى `main` في مهمّتين مستقلتين: تُشغّل مهمة النواة `mvn -B test` داخل `java_core` ثم تحزم ملفات JAR وتُشغّل فحوصات JAR للنواة، وتُشغّل مهمة الواجهة الأمامية `mvn -B test` داخل `frontend`. ولا تنتظر أي من المهمّتين الأخرى. أما اختبارات Python فليست جزءاً من سير العمل هذا، لذا يُعدّ تشغيلها فحصاً محلياً إضافياً.
- تفتح اختبارات الواجهة الأمامية التي تنتهي أسماؤها بـ ‎`*IT` نوافذ JavaFX؛ وهي تحتاج إلى جلسة رسومية، ويوصي ملف README للواجهة الأمامية بتشغيل كل اختبار منها في استدعاء Maven منفصل.
- تُنشئ اختبارات Python مقاطع فيديو وبيانات اصطناعية، فلا تحتاج إلى فيديو حقيقي.

**التمرين:** اختر اختباراً واحداً لكل طبقة (النموذج، والمحلّل، والاستراتيجية، والمتحكّم، والتكامل)، واكتب جملة واحدة عمّا يلتقطه كل اختبار ولا تلتقطه الاختبارات الأخرى.

**نقطة التحقق:** شغّل مجموعات الاختبارات التي لا تحتاج إلى نافذة رسومية، من المجلد الجذري للمستودع:

```powershell
mvn -f java_core/pom.xml -B test
mvn -f frontend/pom.xml -B test
python -m unittest discover -s cv_pipeline/tests -p "test_exporter.py"
python -m unittest discover -s cv_pipeline/tests -p "test_validate_output.py"
```

يختبر ملفا Python أعلاه المصدّر والمتحقّق ولا يحتاجان إلا إلى المكتبة القياسية لـ Python. أما بقية مجموعة اختبارات Python فتحتاج إلى البيئة المجهّزة في [الخطوة 11](#الخطوة-11-خط-معالجة-الرؤية-الحاسوبية).

### الخطوة 10: النواة كملف JAR

**الهدف:** رؤية كيف يُنتج مشروع Maven واحد تطبيقاً ومكتبة صغيرة في الوقت نفسه.

**اقرأ:** [Núcleo como biblioteca (TA-86)](../../java_core/README.md#núcleo-como-biblioteca-ta-86) في ملف README لنواة Java (بالبرتغالية)، وكتلة `maven-jar-plugin` في [`java_core/pom.xml`](../../java_core/pom.xml)، والمثالين [`VerifyCoreJar.java`](../../java_core/examples/core-consumer/VerifyCoreJar.java) و[`CoreConsumer.java`](../../java_core/examples/core-consumer/CoreConsumer.java).

**لاحظ:**

- يُنتج الأمر `mvn package` ملفين: `java_core-1.0-SNAPSHOT.jar` (تطبيق Spring Boot) و`java_core-1.0-SNAPSHOT-core.jar` (أصناف التحليلات فقط).
- يتحدّد الحدّ الفاصل عبر قائمة تضمين (includes) في ملف POM. ولا يفرض المصرّف هذا الحدّ، ولذا يشغّل CI أداة تحقّق تفحص ملف JAR وتستخدم `jdeps`.
- يبني المستهلك قائمة `FrameData` الخاصة به، فلا يعمل التحقق الموجود في المحلّل داخله.
- جرى بحث تقسيم الوحدة ورُفض حالياً، ويسجّل ملف README أسباب ذلك.
- [مرشح الكرة الساكنة التجريبي](../../cv_pipeline/README.md#filtro-opcional-de-bola-parada-ta-141) معطّل افتراضيًا. عند تفعيله، قد تختفي الكرة شبه الساكنة إذا انتظر اللاعب الذي سيستأنف اللعب على مسافة تزيد على 3 أمتار.

**التمرين:** ابنِ ملفّي JAR وشغّل المستهلك المستقل مع وضع ملف JAR الخاص بالنواة وحده في classpath (مسار الأصناف في Java). من المجلد الجذري للمستودع:

```powershell
mvn -f java_core/pom.xml clean package
java java_core/examples/core-consumer/VerifyCoreJar.java java_core/target/java_core-1.0-SNAPSHOT-core.jar java_core/target/java_core-1.0-SNAPSHOT.jar
java -cp java_core/target/java_core-1.0-SNAPSHOT-core.jar java_core/examples/core-consumer/CoreConsumer.java
```

**نقطة التحقق:** ينتهي المستهلك بعبارة `Core JAR consumer: OK`. وقد يطبع المصرّف تحذيرات بشأن فقدان صنف تعليق توضيحي (annotation) من Jackson لأن المستهلك يُصرَّف دون Jackson، لكن هذه التحذيرات لا تُفشل التشغيل.

### الخطوة 11: خط معالجة الرؤية الحاسوبية

**الهدف:** فهم كيفية تحويل البكسلات إلى أمتار وكيفية كتابة ملف JSON، حتى لو لم تُشغّل أي نموذج كشف.

**اقرأ:** أقسام [ملف README لخط معالجة الرؤية الحاسوبية](../../cv_pipeline/README.md) (بالبرتغالية) المتعلقة بالتثبيت النظيف، ومعايرة الملعب، والاختبارات، وتصدير ملف JSON والتحقق منه. ثم اقرأ [`calibration.py`](../../cv_pipeline/src/calibration.py)، و[`exporter.py`](../../cv_pipeline/src/exporter.py)، و[`validate_output.py`](../../cv_pipeline/src/validate_output.py).

**لاحظ:**

- تحسب المعايرة تحويلاً من نقاط البكسل إلى نقاط معروفة في الملعب. وبالنسبة للاعب، تُحوَّل نقطة القدمين (مركز أسفل مربع الكشف)، وليس مركز المربع أبداً.
- يولّد المصدّر قيمتي `frame_id` و`timestamp` بنفسه، ويرفض كتابة أي ملف يفشل في متحقّقه الخاص.
- يتشدّد جانب Python أكثر من جانب Java؛ فعلى سبيل المثال، تُعدّ السرعة بين إطارين خطأً إذا تجاوزت 40 كم/س للاعب أو الحكم، أو 100 كم/س للكرة. وتعرض [الثغرات المفتوحة](../reference/tracking-json-v1.md#tracking-json-v1-contract) في ملف README الجذري (بالإنجليزية) تبعات ذلك.
- لا يتم التحويل من فئتي الفريقين `0` و`1` إلى معرّفي الفريقين `1` و`2` تلقائياً، بل يتطلب الخيار الصريح ‎`--team-ids-zero-based`. ولا يحتوي المشروع على مصنّف فرق؛ إذ يحوّل هذا الخيار فقط المعرّفات التي ينتجها مصنّف توفّره أنت.

**التمرين:** شغّل أولاً اختبارات المصدّر والمتحقّق، فهي لا تتطلب تثبيت أي حزم. من المجلد الجذري للمستودع:

```powershell
python -m unittest discover -s cv_pipeline/tests -p "test_exporter.py" -v
python -m unittest discover -s cv_pipeline/tests -p "test_validate_output.py" -v
```

بعد ذلك، أعدّ البيئة الكاملة، وهي تنزّل حزماً كبيرة الحجم (من بينها PyTorch وUltralytics). تبدأ الأوامر التالية من المجلد الجذري للمستودع، وتدخل إلى `cv_pipeline`، ثم تعود إلى الجذر في النهاية. على Windows PowerShell:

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

إذا منع PowerShell تشغيل نص التفعيل، فنفّذ الأمر التالي مرة واحدة في الجلسة الحالية، كما يذكر ملف README لخط معالجة الرؤية الحاسوبية:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
```

على macOS وLinux:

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

إذا لم يكن `python3.12` موجوداً، فثبّت Python 3.12 أولاً، وفعّل البيئة الافتراضية مجدداً في كل طرفية جديدة.

**نقطة التحقق:** ينجح ملفّا الاختبار السريعان، وبعد الإعداد الكامل يطبع فحص البيئة `Environment is ready.`‎ وتنجح مجموعة الاختبارات كاملةً.

### الخطوة 12: الواجهة الأمامية JavaFX وعميل HTTP الخاص بها

**الهدف:** رؤية كيف يتواصل عميل سطح مكتب مع واجهة API دون مشاركة أي شيفرة معها.

**اقرأ:** [ملف README للواجهة الأمامية](../../frontend/README.md) (بالبرتغالية)، و[`SceneManager`](../../frontend/src/main/java/com/taticanalytics/frontend/app/SceneManager.java)، و[`HomeController`](../../frontend/src/main/java/com/taticanalytics/frontend/controller/HomeController.java) مع [`home.fxml`](../../frontend/src/main/resources/fxml/home.fxml)، و[`AnalyticsApiClient`](../../frontend/src/main/java/com/taticanalytics/frontend/client/AnalyticsApiClient.java)، و[`AnalyticsApiConfig`](../../frontend/src/main/java/com/taticanalytics/frontend/client/AnalyticsApiConfig.java)، و[`ApiTasks`](../../frontend/src/main/java/com/taticanalytics/frontend/concurrent/ApiTasks.java).

**لاحظ:**

- يعيد `AnalyticsApiClient` استخدام كائن `java.net.http.HttpClient` واحد، ويضبط مهل انتظار (timeouts) صريحة، ويُطلق `ApiClientException` مع تصنيف للخطأ (`HTTP_ERROR` و`TIMEOUT` و`CONNECTION_ERROR` وغيرها).
- تُحسم الإعدادات وفق الترتيب التالي: خاصية JVM، ثم متغيّر البيئة، ثم `application.properties`، ثم القيمة الافتراضية المضمّنة. وعند استخدام `mvn javafx:run`، استخدم متغيّرات البيئة لأن الإضافة لا تمرّر خيارات ‎`-D` إلى آلة JVM الخاصة بالتطبيق.
- تحجز استدعاءات العميل الخيط الذي يستدعيها، ولذلك يشغّلها `ApiTasks` على مجموعة صغيرة من خيوط الخلفية (daemon thread pool) ويسلّم النتائج إلى خيط JavaFX. وتحمي المتحكّمات نفسها من النتائج التي تصل بعد أن تصبح الشاشة أو الطلب غير حاليين.
- تتكوّن الشاشات من ملفات FXML مع صنف متحكّم لكل شاشة، ويبدّل `SceneManager` العقدة الجذرية لـ `Scene` واحد.
- تنسخ الواجهة الأمامية أشكال الاستجابات إلى حزمة `model` الخاصة بها بدلاً من الاعتماد على النواة.
- يبدأ زر إعادة المحاولة في `home.fxml` مخفياً (`visible="false"`‎). ولا يُظهره `HomeController` إلا عند فشل الاستعلام عن قائمة اللاعبين، ثم يخفيه مجدداً عند بدء استعلام جديد.

**التمرين:** شغّل واجهة API على المنفذ 8080 (الإعداد الافتراضي للعميل) في الطرفية A من المجلد الجذري للمستودع:

```powershell
mvn -f java_core/pom.xml spring-boot:run "-Dspring-boot.run.arguments=--server.address=127.0.0.1"
```

في الطرفية B، شغّل النافذة من المجلد `frontend`:

```powershell
cd frontend
mvn clean javafx:run
```

بعد ذلك، اتّبع مسار الفشل بهذا الترتيب:

1. انتظر حتى تُحمَّل قائمة اللاعبين، ثم اختر لاعباً وانقر على **Analisar jogador** («تحليل اللاعب») لتُفتح شاشة التحليل.
2. أوقف واجهة API في الطرفية A بالضغط على Ctrl+C.
3. انقر على **Voltar** («رجوع») للعودة إلى الشاشة الرئيسية؛ فتبدأ الشاشة استعلاماً جديداً يفشل ويعرض رسالة اتصال تبدأ بعبارة "Não foi possível conectar ao servidor de análises" («تعذّر الاتصال بخادم التحليلات»)، ويُظهر الزر **Tentar novamente** («إعادة المحاولة»).
4. شغّل واجهة API مجدداً في الطرفية A، ثم انقر على **Tentar novamente**؛ فتُحمَّل قائمة اللاعبين ويختفي الزر.

التسميات المذكورة أعلاه هي النصوص البرتغالية الظاهرة في الشاشة. ويمكنك تغيير عنوان واجهة API عبر متغيّر البيئة `TATICANALYTICS_API_BASE_URL`. وعند الانتهاء، أغلق النافذة وأوقف واجهة API، ثم عُد إلى المجلد الجذري للمستودع عبر `cd ..`‎.

**نقطة التحقق:** من المجلد الجذري للمستودع:

```powershell
mvn -f frontend/pom.xml -B "-Dtest=AnalyticsApiClientTest,ApiErrorTranslatorTest,FieldTransformTest" test
```

### الخطوة 13: الرفع مع عرض التقدم وحالات اللوحات

**الهدف:** دراسة أكثر شيفرة عميل تعقيداً في المشروع: بث ملف على دفعات (streaming)، وإبلاغ التقدّم، والإلغاء.

**اقرأ:** [`MatchUploadController`](../../frontend/src/main/java/com/taticanalytics/frontend/controller/MatchUploadController.java)، والدالة `uploadMatch` في [`AnalyticsApiClient`](../../frontend/src/main/java/com/taticanalytics/frontend/client/AnalyticsApiClient.java)، و[`MatchUploadBody`](../../frontend/src/main/java/com/taticanalytics/frontend/client/MatchUploadBody.java)، و[`TrackingFileValidator`](../../frontend/src/main/java/com/taticanalytics/frontend/client/TrackingFileValidator.java)، و[`DataStateView`](../../frontend/src/main/java/com/taticanalytics/frontend/component/DataStateView.java). ويُشرح السلوك تحت قسمي "Upload de partida" و"Tela de envio de partida" في ملف README للواجهة الأمامية.

```mermaid
sequenceDiagram
    participant U as MatchUploadController
    participant T as ApiTasks<br/>(خيط في الخلفية)
    participant C as AnalyticsApiClient
    participant S as نواة<br/>API
    U->>T: submit(uploadMatch(file, progress))
    T->>C: uploadMatch
    C->>C: التحقق المحلي من الملف (الامتداد، الحجم، الصياغة، البنية العليا)<br/>JSON
    C->>S: POST /matches (multipart)<br/>MatchUploadBody
    C-->>U: استدعاءات التقدم (البايتات المسلمة للعميل)
    S->>S: تحليل البيانات والتحقق من صحتها<br/>(v1)
    S-->>C: استجابة<br/>201 + matchId
    C-->>T: matchId
    T-->>U: نجاح على خيط الواجهة<br/>(JavaFX)
    U->>U: فتح لوحة المباراة<br/>(matchId)
```

**لاحظ:**

- يتحقق `TrackingFileValidator` قبل أي طلب من أن للملف الامتداد ‎`.json`، وأنه ملف عادي، وأن حجمه لا يتجاوز 640 MiB. كما يقرأ صياغة JSON والبنية العليا للتأكد من وجود كائن يحوي مصفوفة `frames`، لكنه لا يفحص الإطارات أو الكيانات لأن الخادم يتولّى ذلك، كما يقارن حجم الملف ووقت تعديله قبل هذا الفحص وبعده.
- عند فتح عميل HTTP لمجرى القراءة، يتحقق `MatchUploadBody` مجدداً من أن الملف لم يتغير، كما يتحقق من عدد البايتات المقروءة أثناء الإرسال.
- يحسب شريط التقدّم البايتات المسلّمة إلى عميل HTTP؛ فلا يعني الوصول إلى 100% أن الخادم قد استلم الملف أو عالجه.
- لا توجد إعادة محاولة تلقائية؛ إذ بعد انتهاء المهلة أو الإلغاء قد يكون الخادم قد سجّل المباراة فعلاً، وقد يؤدي تكرار الرفع إلى إنشاء نسخة مكرّرة وإزاحة مباراة أقدم.
- يمتلك `DataStateView` أربع حالات (`LOADING` و`CONTENT` و`EMPTY` و`ERROR`) مع إجراء لإعادة المحاولة، وتستخدمه اللوحات لتعرض جميعها الإخفاقات بالأسلوب نفسه.
- وُضع فحص الحجم لأن `HttpClient` في JDK 17 قد يفشل بإطلاق `IOException` قبل أن يقرأ استجابة `413` (راجع [REST API](../README.md#rest-api) بالإنجليزية).

**التمرين:** اقرأ اختبارات العميل التي تستخدم خادماً بديلاً (stub server) محلياً (`MatchUploadClientTest` و`MatchUploadFailureCasesTest` و`MatchUploadLocalFailureTest`)، وأعدّ قائمة بحالات الفشل. بعد ذلك، في جلسة رسومية، شغّل اختبار النافذة لشاشة الرفع.

**نقطة التحقق:**

```powershell
mvn -f frontend/pom.xml -B "-Dtest=MatchUploadBodyTest,TrackingFileValidatorTest,MatchUploadClientTest,MatchUploadFailureCasesTest,MatchUploadLocalFailureTest" test
mvn -f frontend/pom.xml "-Dtest=MatchUploadViewIT" test
```

يفتح الأمر الثاني نافذة مقابل خادم بديل محلي؛ شغّله بمفرده في جلسة رسومية.

---

## الجزء 3: كيف تبدأ البناء

تعيد خارطة الطريق هذه بناء مشروع مماثل في خطوات صغيرة؛ فكل مرحلة تُصرَّف بنجاح وتنتهي باختبار تكتبه أنت. أنشئ مستودعك الفارغ الخاص، واكتب نسختك من كل مرحلة أولاً، ثم قارنها بالملفات المذكورة في العمود الأخير. استخدم هذا المستودع بوصفه حلاً مرجعياً، ولا تنسخ الملفات دون قراءتها.

**إعداد المشروع.** قبل المرحلة 1، اختر إعدادات البناء بنفسك: مشروع Maven يضم `src/main/java` للشيفرة و`src/test/java` للاختبارات، وإصدار Java 17، وJUnit 5، وإصداراً من إضافة Maven Surefire يشغّل اختبارات JUnit 5. ويعرض [`java_core/pom.xml`](../../java_core/pom.xml) اختياراً عملياً جاهزاً. احتفظ بمباراة العيّنة بوصفها مورداً للاختبارات حتى تتمكن كل مرحلة من تحميلها. ونفّذ `mvn test` في نهاية كل مرحلة، واجعل كل مرحلة تضيف اختباراً واحداً على الأقل يعبر الحدّ الفاصل الجديد (مثلاً من نص JSON إلى الإطارات، أو من HTTP إلى الخدمة).

### المراحل

<div dir="rtl">

| # | ما تبنيه | كيف تتحقق منه | قارن مع |
| --- | --- | --- | --- |
| 1 | مشروع Maven من الإعداد أعلاه، مع نموذج يضم `Entity` و`Player` و`Ball` و`FrameData`. | اختبار يبني إطاراً يدوياً ثم يقرأه مجدداً. | [`FrameDataTest`](../../java_core/src/test/java/com/taticanalytics/model/FrameDataTest.java) |
| 2 | محلّل يحوّل نص Tracking JSON إلى قائمة إطارات عبر سجلات DTO. ابدأ بـ [المثال الصالح](../reference/tracking-json-v1.md#valid-example) (بالإنجليزية) في عقد v1. | اختبار يحلّل المثال ويتحقق من أعداد الكيانات. | [`JsonFrameParser`](../../java_core/src/main/java/com/taticanalytics/io/JsonFrameParser.java)، [`JsonFrameParserTest`](../../java_core/src/test/java/com/taticanalytics/io/JsonFrameParserTest.java) |
| 3 | التحقق من المدخلات: رفض الحقل الإلزامي المفقود، واستبعاد الكيان البعيد خارج الملعب، وتقييد التجاوزات الصغيرة ضمن الحدود. | اختبار واحد لكل قاعدة في [Validation on load](../README.md#validation-on-load-ta-76) (بالإنجليزية). | [`CoordinateSanitizerTest`](../../java_core/src/test/java/com/taticanalytics/validation/CoordinateSanitizerTest.java) |
| 4 | أول مقياس: المسافة الإجمالية للاعب واحد، مكتوبةً مباشرةً في صنف خدمة، مع تطبيق قاعدة الاستمرارية منذ البداية. | اختبار بمباراة من إطارين ومسافة معروفة، واختبار ثانٍ بوجود فجوة في معرّفات الإطارات. | [`AnalyticsServiceTest`](../../java_core/src/test/java/com/taticanalytics/service/AnalyticsServiceTest.java) |
| 5 | نمط Strategy: استخرج المقياس خلف واجهة، ثم أضف السرعة القصوى والـ heatmap والاستحواذ بوصفها استراتيجيات، بحيث يتشارك الاستحواذ لكل لاعب ولكل فريق صنفاً واحداً. | تستمر الاختبارات القديمة بالنجاح دون تعديل، وتستدعي الاختبارات الجديدة كل استراتيجية مباشرةً. | [`service.strategy`](../../java_core/src/main/java/com/taticanalytics/service/strategy/) |
| 6 | نمط Observer: انشر تغيّرات الاستحواذ دون تغيير نوع القيمة التي يُرجعها الحساب. | اختبار مع مراقب يدوّن الأحداث على مباراة فيها تغيّر استحواذ معروف. | [`AnalyticsServicePossessionObserverTest`](../../java_core/src/test/java/com/taticanalytics/service/AnalyticsServicePossessionObserverTest.java) |
| 7 | واجهة برمجة تطبيقات Spring Boot تضم نقاط نهاية `GET` للمقاييس، وتحققاً من معاملات الاستعلام، ومعالج أخطاء واحداً. أضف نقطة نهاية للقائمة مثل `GET /players` تُرجع اللاعبين والكرة والحكّام في المباراة، فيتمكن العميل من الاحتفاظ بالعناصر التي نوعها `player` فقط. | اختبارات ‎`@WebMvcTest` مع `MockMvc`، بما يشمل حالة `400` ونقطة نهاية القائمة. | [`AnalyticsControllerTest`](../../java_core/src/test/java/com/taticanalytics/controller/AnalyticsControllerTest.java)، [`AnalyticsEntityListingTest`](../../java_core/src/test/java/com/taticanalytics/controller/AnalyticsEntityListingTest.java) |
| 8 | الرفع: نقطة نهاية بصيغة multipart، ومخزن في الذاكرة بسعة ثابتة، وإطارات مجمَّدة، ومعامل `matchId`. | اختبار تكامل على منفذ متاح، واختبار تزامن يُوقف قارئاً مؤقتاً عند نقطة محدّدة. | [`MatchUploadIntegrationTest`](../../java_core/src/test/java/com/taticanalytics/controller/MatchUploadIntegrationTest.java)، [`MatchStoreConcurrencyTest`](../../java_core/src/test/java/com/taticanalytics/service/MatchStoreConcurrencyTest.java) |
| 9 | التكامل المستمر (CI): سير عمل واحد يشغّل الاختبارات عند كل pull request. يمكنك إضافته بعد المرحلة 1 وتوسيعه مع كل وحدة؛ ويستخدم المشروع مهمّتين مستقلتين للنواة والواجهة الأمامية. | طلب دمج (pull request) يفشل عندما يفشل أحد الاختبارات. | [`test.yml`](../../.github/workflows/test.yml) |
| 10 | نافذة JavaFX بسيطة مع عميل HTTP: عند بدء التشغيل، استدعِ نقطة نهاية القائمة من المرحلة 7 خارج خيط الواجهة، واعرض العناصر التي نوعها `player`. | اختبار عميل مقابل خادم بديل يُرجع قائمة فيها لاعب والكرة وحكم، وتشغيل يدوي مقابل واجهة API الخاصة بك. | [`AnalyticsApiClientTest`](../../frontend/src/test/java/com/taticanalytics/frontend/client/AnalyticsApiClientTest.java)، [`HomeController`](../../frontend/src/main/java/com/taticanalytics/frontend/controller/HomeController.java) |
| 11 | لوحة إحصاءات ولوحة heatmap تستدعيان نقطتي نهاية الإحصاءات والـ heatmap، مع رسم الملعب والتحويل من المتر إلى البكسل. | اختبار وحدة للتحويل يفحص زوايا الملعب، واختبارات عميل مقابل خادم بديل تتحقق من المسار ومعاملات الاستعلام في كل استدعاء لوحة. | [`FieldTransformTest`](../../frontend/src/test/java/com/taticanalytics/frontend/component/FieldTransformTest.java) |
| 12 | الرفع من النافذة مع الفحوصات المحلية وعرض التقدّم والإلغاء. | اختبارات لكل فشل محلي (نوع الملف، الحجم، JSON غير صالح، ملف متغيّر)، ولاستجابة خطأ HTTP، ولعملية رفع ملغاة. | [`TrackingFileValidatorTest`](../../frontend/src/test/java/com/taticanalytics/frontend/client/TrackingFileValidatorTest.java)، [`MatchUploadBodyTest`](../../frontend/src/test/java/com/taticanalytics/frontend/client/MatchUploadBodyTest.java)، [`MatchUploadClientTest`](../../frontend/src/test/java/com/taticanalytics/frontend/client/MatchUploadClientTest.java) |
| 13 | حالات اللوحات: التحميل، والمحتوى، والفراغ، والخطأ مع إعادة المحاولة، في مكوّن واحد قابل لإعادة الاستخدام. | اختبار نافذة يمرّ عبر كل حالة منها. | [`DataStateViewIT`](../../frontend/src/test/java/com/taticanalytics/frontend/component/DataStateViewIT.java) |
| 14 (اختياري) | مُنتِج بلغة Python: عرّف المعايرة، وصدّر ملف JSON، وتحقق منه بنص برمجي، ثم مرّره إلى النواة الخاصة بك. | اختبارات وحدة ببيانات اصطناعية، وتشغيل المتحقّق على الملف المصدّر. | [`exporter.py`](../../cv_pipeline/src/exporter.py)، [`validate_output.py`](../../cv_pipeline/src/validate_output.py) |
| 15 (اختياري) | احزم أصناف التحليلات في ملف JAR ثانٍ وتحقق من الحدّ الفاصل في CI. | مستهلك يعمل بوجود ملف JAR ذاك وحده في classpath. | [`CoreConsumer.java`](../../java_core/examples/core-consumer/CoreConsumer.java) |

</div>

لا تبنِ الواجهة الأمامية قبل أن تعمل واجهة API، ولا تبنِ واجهة API قبل أن تكون للمقاييس اختبارات؛ فبذلك تُفحَص كل طبقة مقابل الطبقة التي تحتها. واكتب العقد (المرحلة 2) قبل وجود جانب الرؤية الحاسوبية، واستخدم ملفات JSON مكتوبة يدوياً إلى حين وجود مُنتِج، مما يتيح تطوير جانبي Java وPython باستقلالية.

### قرارات تستحق الاقتداء

لكل قرار قسمٌ في التوثيق يسجّل أسبابه وتكاليفه (الأقسام باللغة الإنجليزية).

- **اكتب عقد البيانات أولاً.** اتفاقية JSON v1 هي ما سمح لجانبي Python وJava بالتقدّم باستقلالية. راجع [العقد (contract)](../README.md#tracking-json-v1-contract).
- **حلّل البيانات إلى DTO ثم حوّلها إلى النموذج.** يجب ألا تتحول قيمة JSON المفقودة إلى صفر. راجع [DTO](../README.md#data-transfer-object-dto).
- **استبعد الكيان التالف لا الملف كله.** لا ينبغي لقراءة واحدة سيئة أن تُفسد مباراة كاملة، لكن غياب حقل إلزامي يمثّل خرقاً للعقد ويستوجب رفض الملف. راجع [سبب الاستبعاد](../README.md#validation-on-load-ta-76).
- **واجهة Facade واحدة واستراتيجيات متعددة.** تعني إضافة مقياس جديد إضافة صنف جديد. راجع [Strategy](../README.md#design-pattern-strategy-ta-77).
- **احتسب الاستحواذ لصاحب الاستحواذ السابق.** يتجنب هذا منح الوقت للاعبٍ لم يكتسب الكرة إلا لاحقاً. راجع [Temporal state](../README.md#temporal-state-avoiding-retroactive-attribution).
- **انشر بيانات غير قابلة للتغيير للقُرّاء المتزامنين.** ابنِ، ثم جمّد، ثم شارك. راجع [`FrameData`](../README.md#framedata).
- **احتفظ بالثوابت في صنف واحد.** توجد أبعاد الملعب ونصف قطر الاستحواذ والتسامحات في `MatchConstants`.
- **أبقِ العميل مستقلاً عن شيفرة الخادم.** تتواصل الواجهة الأمامية عبر HTTP وتحتفظ بأنواع استجاباتها الخاصة، مما يسمح للخادم بالتغيير داخلياً.
- **دوّن القرار كتابةً.** يسجّل ملف README لنواة Java وقسم المعمارية سبب عدم تقسيم الوحدة، ومتى ينبغي إعادة النظر في ذلك.

### الأخطاء الشائعة

<div dir="rtl">

| الخطأ الشائع | ما الذي حدث | اقرأ |
| --- | --- | --- |
| البكسلات بدلاً من الأمتار | احتوت عيّنة قديمة على إحداثيات بالبكسل؛ فعادت الـ heatmap فارغة بصمت وجاءت المسافات خاطئة دون أي رسالة خطأ. | [Coordinate units](../README.md#coordinate-units-ta-43) |
| الكيانات الغائبة | اللاعب المحجوب أو الخارج عن نطاق الرؤية يغيب عن الإطار. لا تكرّر المواضع ولا تستكملها بالتقريب، ولا تعامل الفجوة على أنها حركة صفرية. | [Contract](../README.md#tracking-json-v1-contract)، [continuity](../README.md#frame-continuity-rule) |
| الإطارات غير المتتالية | تتراكم المجاميع فقط بين معرّفات إطارات متتالية يكون كلاهما في حالة اللعب الجاري؛ وأي فجوة تُنقص المجاميع. | [Continuity rule](../README.md#frame-continuity-rule) |
| المعرّفات | الكرة تحمل 0، وتبدأ معرّفات اللاعبين من 1، والحكّام من 1000. قد يتصادم معرّف لاعب يصل إلى 1000 مع حكم، فيوقف المصدّر العملية. كما أن إعادة استخدام معرّف بعد فجوة يجمع مسارين (tracks) في لاعب واحد. | [Open gaps](../reference/tracking-json-v1.md#open-gaps-in-the-v1-agreement-ta-50) |
| غياب إعادة التعرّف على الهوية | لا يتضمن العقد قاعدة لدمج المسارات. إذا فقد مُنتِجٌ يتتبّع الكائنات أحدها، يحصل الكائن على معرّف جديد عند عودته، وتبقى مقاييس المسارين منفصلتين. ولا يتتبّع هذا المستودع الكائنات عبر الإطارات بعد. | [Contract](../README.md#tracking-json-v1-contract) |
| ترقيم خاطئ للفرق | قد يُنتج مصنّف الفرق القيمتين 0 و1، بينما يشترط العقد 1 و2؛ والتحويل صريح عبر ‎`--team-ids-zero-based`. | [Format agreement](../reference/tracking-json-v1.md#format-agreement-ta-50) |
| حدود السرعة في Python فقط | يرفض متحقّق Python أي سرعة تتجاوز 40 كم/س للاعبين والحكام و100 كم/س للكرة (افتراضيًا)، مما يجعل تسديدة قوية جدًا توقف التصدير المباشر. | [Open gaps](../reference/tracking-json-v1.md#open-gaps-in-the-v1-agreement-ta-50) |
| حواف الـ heatmap | كان الموضع الواقع تماماً على الحافة البعيدة يُستبعَد، وكانت القيمة السالبة الصغيرة تقع في العمود 0 لأن التحويل إلى `int` يقتطع باتجاه الصفر. | [`HeatmapGrid`](../README.md#heatmapgrid) |
| القيم الافتراضية للأنواع الأولية | يتحول الرقم المفقود المقروء في نوع أولي (primitive) إلى صفر بصمت؛ استخدم الأنواع المغلّفة (wrapper types) للمدخلات. | [DTO](../README.md#data-transfer-object-dto) |
| الحالة القابلة للتغيير المشتركة | يتلقّى المراقب المسجَّل (subscribed) في استراتيجية مشتركة أحداث كل عملية حساب، فيخلط الخط الزمني بين الحسابات؛ مرّر مراقباً جديداً لكل استدعاء بدلاً من ذلك. | [Observing possession](../README.md#observing-possession-ta-83) |
| اتجاه المحور | يتزايد `y` في بيانات التتبّع نحو الأسفل، بينما يتزايد `y` الديكارتي نحو الأعلى؛ وخلطهما يعكس الصورة رأسياً. | صنف `FieldTransform` في [ملف README للواجهة الأمامية](../../frontend/README.md) (قسم "Componente do campo") |
| الملفات المرفوعة كبيرة الحجم | قد يغلق الخادم الاتصال بعد كتابة `413`، وقد يُطلق `HttpClient` في JDK 17 استثناء `IOException` قبل قراءتها؛ لذا افحص الحجم محلياً. | [REST API](../README.md#rest-api) |
| حجز خيط الواجهة | استدعاءات العميل حاجزة؛ شغّلها في مهام خلفية وتجاهل النتائج القديمة. | [`ApiTasks`](../../frontend/src/main/java/com/taticanalytics/frontend/concurrent/ApiTasks.java) |
| إعادة محاولة الرفع | لا يثبت انتهاء المهلة أن الخادم تجاهل الملف، فقد تسجّله إعادة المحاولة التلقائية مرتين. | ملف README للواجهة الأمامية، قسم "Upload de partida" |
| علامة BOM في JSON | يرفض المتحقّق ملفات UTF-8 التي تحوي BOM، بينما يكتب الأمر `Set-Content -Encoding utf8` في Windows PowerShell 5.1 هذه العلامة. | [How to validate the example](../reference/tracking-json-v1.md#how-to-validate-the-example) |

</div>

---

## مسرد المصطلحات

يُعدّ هذا المسرد أيضاً مرجع المصطلحات للترجمات، ويوضّح العمود الثالث كيف تتعامل الترجمة مع كل مصطلح. تعني **حافظ عليه** (Keep) أن المصطلح معرّف أو اسم ملف أو قيمة أو اسم منتج أو نص يعرضه البرنامج، فتُبقيه الترجمة كما هو مكتوب. وتعني **ترجم** (Translate) أن الترجمة تستخدم مقابلاً عربياً ثابتاً للمصطلح في النص كله. وتعني **حافظ عليه واشرحه** (Keep and explain) أن الاسم الإنجليزي شائع في المجال، فتُبقيه الترجمة بالإنجليزية وتشرحه مرة واحدة عند أول استخدام له. ولا تغيّر الترجمة الشيفرة أو الأوامر أو أسماء الملفات أو مفاتيح JSON أو الصيغ أو رسائل الاختبارات أو النصوص البرتغالية في الواجهة.

<div dir="rtl">

| المصطلح | المعنى هنا | قاعدة الترجمة |
| --- | --- | --- |
| بيانات التتبّع (Tracking data) | مواضع الكرة واللاعبين والحكّام، إطاراً بعد إطار. ويبقى Tracking JSON بصيغته الإنجليزية بوصفه اسم التنسيق. | ترجم |
| إطار (Frame) | حالة الملعب في لحظة واحدة: `frame_id` و`timestamp` والكيانات المرئية. | ترجم |
| كيان (Entity) | أي عنصر له معرّف وموضع: `Player` أو `Referee` أو `Ball`. | ترجم في النص. حافظ على `Entity` بوصفه اسم صنف. |
| معرّف (ID) | الرقم الذي يعرّف كياناً أو إطاراً، ويُكتب `id` داخل الشيفرة وJSON فقط. | ترجم |
| ملعب (Pitch) | أرضية ملعب كرة القدم. يستخدم الدليل دائماً «ملعب» في النص (و«حقل» لبيانات JSON)، ولا تظهر "field" إلا داخل المعرّفات مثل `FieldCanvas`. | ترجم |
| إحداثيات الملعب (Pitch coordinates) | الإحداثي `x` على امتداد الطول (0 إلى 105 م) والإحداثي `y` على امتداد العرض (0 إلى 68 م)، ونقطة الأصل في الزاوية العلوية اليسرى. | ترجم |
| معايرة (Calibration) | تحويل من بكسلات الفيديو إلى أمتار الملعب، يُبنى من نقاط مرجعية معروفة. | ترجم |
| تحويل إسقاطي (Homography) | مصفوفة 3 × 3 تربط النقاط بين منظورين لمستوى واحد، مثل الصورة والملعب. | ترجم |
| نقطة القدمين (Foot point) | مركز أسفل مربع الكشف، ويُستخدم بوصفه موضع اللاعب. | ترجم |
| كشف (Detection) | العثور على الكائنات في إطار فيديو واحد. | ترجم |
| مسار (Track) | تسلسل مواضع كائن واحد عبر الإطارات. | ترجم |
| إعادة التعرّف على الهوية (Re-identification) | التعرّف على أن مساراً جديداً يعود لكائنٍ شوهد سابقاً. | ترجم |
| رصدة (Observation) | سجلٌ مُعدّ لكائن في إطار واحد بالمتر يُسلَّم إلى المصدّر. | ترجم |
| مُنتِج (Producer) | برنامج يكتب ملف Tracking JSON، مثل خط معالجة الرؤية الحاسوبية. | ترجم |
| استحواذ (Possession) | احتساب السيطرة على الكرة للاعب الأقرب إليها ضمن نصف قطر محدّد، مع احتساب الزمن لصاحب الاستحواذ السابق. | ترجم |
| Heatmap (خريطة حرارية) | شبكة تعرض الوقت المتراكم الذي يُقضى في كل خلية من الملعب. | حافظ عليه واشرحه |
| قاعدة الاستمرارية (Continuity rule) | لا تتراكم المقاييس إلا عبر الإطارات المتتالية التي يكون كلاهما في حالة اللعب الجاري. | ترجم |
| مقياس (Metric) | قيمة تُحسب من الإطارات، مثل المسافة أو السرعة أو الاستحواذ أو الـ heatmap. | ترجم |
| `IN_PLAY`، `OUT_OF_PLAY`، `HALF_TIME` | قيم `GameStatus` لكل إطار (في النص: اللعب الجاري، توقف اللعب أو الكرة خارج اللعب، الاستراحة بين الشوطين). | حافظ عليه |
| Strategy | نمط تصميم يضع خوارزميات قابلة للتبديل خلف واجهة واحدة. | حافظ عليه واشرحه |
| Observer | نمط تصميم يُشعر فيه الكائن المشتركين عند وقوع الأحداث. | حافظ عليه واشرحه |
| DTO | كائن بسيط يعكس بنية البيانات الواردة قبل تحويلها إلى كائن مجال. | حافظ عليه واشرحه |
| Facade | صنف واحد (`AnalyticsService`) يخفي مجموعة من المكوّنات المتعاونة خلف دوال بسيطة. | حافظ عليه واشرحه |
| تجميد (Freeze) | جعل الإطار وكياناته للقراءة فقط قبل مشاركتها بين خيوط التنفيذ. | ترجم في النص. حافظ على `freeze()`‎. |
| رفع (Upload) | إرسال ملف تتبّع إلى واجهة API. | ترجم |
| إزاحة (Eviction) | إزالة أقدم مباراة مرفوعة عندما يمتلئ المخزن. | ترجم |
| `matchId` | المعرّف الفريد (UUID) الذي تُرجعه واجهة API لمباراة مرفوعة. | حافظ عليه |
| Multipart | تنسيق جسم طلب HTTP المستخدم لرفع ملف. | حافظ عليه واشرحه |
| FXML | تنسيق XML لوصف شاشات JavaFX. | حافظ عليه |
| شاشة ولوحة (Screen and panel) | الشاشة هي عرض النافذة الكامل، واللوحة هي جزء من شاشة. | ترجم |
| نقطة التحقق (Checkpoint) | الأمر في نهاية كل خطوة للتحقق من فهمك. | ترجم |
| مرحلة (Milestone) | مرحلة واحدة من خارطة طريق البناء في الجزء 3. | ترجم |
| اختبار مؤقت (Temporary test) | ملف اختبار تنشئه من أجل تمرين ثم تحذفه بعد الانتهاء. | ترجم |
| خادم بديل (Stub server) | خادم محلي صغير يردّ باستجابات ثابتة، ويُستخدم في اختبارات العميل. | ترجم |
| JavaFX Application Thread | الخيط الوحيد المسموح له بتعديل الواجهة المرئية (في النص: خيط JavaFX). | حافظ عليه |
| Bean | كائن يُنشئه Spring ويربطه تلقائياً. | حافظ عليه واشرحه |
| CORS | قاعدة المتصفح التي تحدّد الصفحات المسموح لها باستدعاء واجهة API من أصل مختلف. | حافظ عليه واشرحه |
| CI | التكامل المستمر: تشغيل الاختبارات تلقائياً عند كل pull request. | حافظ عليه واشرحه |

</div>

## المراجع الرسمية

مصادر رسمية فقط؛ ويُشار إلى صفحات المشاريع متعددة الإصدارات عبر الصفحة الرئيسية لكل مشروع.

**لغة Java وأدوات البناء**

- [توثيق Java SE 17](https://docs.oracle.com/en/java/javase/17/) وموقع [dev.java](https://dev.java/)
- [توثيق Apache Maven](https://maven.apache.org/guides/)
- [دليل مستخدم JUnit 5.10.2](https://docs.junit.org/5.10.2/user-guide/)، وهو الإصدار الذي تستخدمه الواجهة الأمامية
- [مشروع Jackson](https://github.com/FasterXML/jackson)

**إطار Spring والويب**

- [موقع Spring Boot](https://spring.io/projects/spring-boot)
- [معيار دلالات HTTP (RFC 9110)](https://www.rfc-editor.org/rfc/rfc9110.html)
- [معيار JSON (RFC 8259)](https://www.rfc-editor.org/rfc/rfc8259)

**واجهة JavaFX**

- [موقع OpenJFX](https://openjfx.io/)
- [أداة Scene Builder](https://gluonhq.com/products/scene-builder/)

**لغة Python والرؤية الحاسوبية**

- [توثيق Python](https://docs.python.org/3/)، بما في ذلك [وحدة `unittest`](https://docs.python.org/3/library/unittest.html)
- [توثيق OpenCV](https://docs.opencv.org/)
- [توثيق Ultralytics](https://docs.ultralytics.com/)

**الأدوات**

- [توثيق Git](https://git-scm.com/doc)
- [توثيق GitHub Actions](https://docs.github.com/en/actions)
- [أداة Mermaid](https://mermaid.js.org/)

**كرة القدم**

- [قوانين اللعبة من IFAB: أرضية الملعب](https://www.theifab.com/laws/latest/the-field-of-play/)، وهو المرجع الذي تستخدمه الواجهة الأمامية في رسم الملعب.

## ما لا يفعله المشروع بعد

لا يَعِد هذا الدليل بأي شيء يتجاوز هذه القائمة. راجع قسمي [Current Limitations](../README.md#current-limitations) و[Roadmap](../README.md#roadmap) (بالإنجليزية) للاطلاع على التحديثات.

- **لا يوجد تحويل متكامل من الفيديو إلى JSON.** لا يتتبّع خط معالجة الرؤية الحاسوبية الكيانات عبر الإطارات ولا يصنّف الفرق بعد؛ إذ يعمل الكشف على إطار واحد فقط، ويتلقّى المصدّر رصدات تعدّها بنفسك. كما أن لجودة الكشف على اللقطات الحقيقية ثغرات معروفة، مثل تفويت بعض اللاعبين أو رصد كائنات خارج الملعب.
- **لا تُعالَج الكاميرا المتحركة.** تُجرى المعايرة انطلاقاً من إطار مفتاحي (keyframe)، ومتابعة حركة الكاميرا مُخطّط لها لاحقاً.
- **لا توجد مصادقة ولا تخزين دائم.** تبقى المباريات المرفوعة في الذاكرة (4 مباريات لكل نسخة) وتختفي عند إعادة التشغيل؛ لذا شغّل واجهة API على `127.0.0.1`.
- **لا توجد نقطة نهاية للتنزيل.** يقتصر التصدير إلى CSV على تطبيق سطر الأوامر فقط.
- **لا يمكن رفع حالة الاستراحة بين الشوطين.** لا يملك مخطط v1 طريقة لنقل `HALF_TIME`، واستنتاج توقف اللعب (الكرة خارج اللعب) معطّل افتراضياً وتقريبي.
- **لا يُنشر بوصفه مكتبة.** ملف JAR الخاص بالنواة هو ‎`1.0-SNAPSHOT` دون ضمان توافق ودون مستودع بعيد.
- **الواجهة الأمامية جزئية.** توجد لوحات الاستحواذ وترتيب المسافات بوصفها مكوّنات لكنها غير قابلة للوصول عبر التنقّل، وتعرض الشاشات نصوصاً بالبرتغالية، وتحتاج اختبارات النوافذ إلى جلسة رسومية.
- **يتضمّن عقد v1 ثغرات مفتوحة.** من أمثلتها حدّ السرعة على الكرة، وتصادم المعرّفات، واللاعبون ذوو الفريق غير المعروف، وإعادة استخدام معرّف بعد فجوة.
- **لا يوجد تتبّع ولا إعادة تعرّف على الهوية.** لا تُتابَع الكائنات عبر الإطارات؛ وإذا وفّر مُنتِجٌ مسارات وفقد أحدها، يعود الكائن بمعرّف جديد.
- **لا يوجد كشف لأحداث المباراة.** لا يكشف المشروع التمريرات أو التسديدات أو غيرها من الأحداث من الفيديو؛ إذ يُبلغ Observer عن تغيّرات الاستحواذ التي تحسبها النواة من المواضع، كما أن استنتاج توقف اللعب اختياري وتقريبي.
- **تتبع الترجمات النص الإنجليزي.** النسخ بالبرتغالية (البرازيل) والإسبانية والإيطالية والألمانية والفرنسية والعربية هي ترجمات للنسخة الإنجليزية؛ وفي حال وجود اختلاف، فإن النص الإنجليزي هو المرجع.
