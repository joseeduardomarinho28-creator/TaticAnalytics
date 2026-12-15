# Java Core

[Project README](../README.md) · [Documentation index](../docs/README.md) · [Architecture](../docs/README.md#architecture) · [REST API](../docs/README.md#rest-api) · [Tracking JSON v1 contract](../docs/reference/tracking-json-v1.md)

O módulo roda com JDK 17 e Maven. Na pasta `java_core`, execute os testes e inicie a API em loopback.

```powershell
mvn test
mvn spring-boot:run "-Dspring-boot.run.arguments=--server.address=127.0.0.1 --server.port=18081"
```

Para executar apenas a integração HTTP, use `mvn "-Dtest=MatchUploadIntegrationTest" test`. O teste sobe o servidor em uma porta livre de loopback e cobre as consultas, os limites de multipart e os uploads concorrentes. Encerre a API iniciada manualmente com Ctrl+C.

Na [imagem do aplicativo para Windows](../frontend/EMPACOTAMENTO-WINDOWS.md), o frontend inicia o JAR executável com o runtime incluído e restringe a API a `127.0.0.1:8080`. A imagem utiliza um canal de entrada padrão para vincular a duração do servidor ao processo do aplicativo. A execução manual do JAR ou via Maven usa o ciclo de vida habitual do Spring Boot.

### Uso local e política CORS

Para desenvolvimento e apresentações locais, execute a API em loopback com `--server.address=127.0.0.1`, como no comando acima. Sem esse argumento, o Spring Boot escuta em todas as interfaces de rede. O JavaFX usa o cliente HTTP nativo e funciona sem configuração de CORS.

Em um navegador, a política CORS controla o acesso de páginas de outra origem às rotas em `/api/v1/analytics/`. Por padrão, aceita `http://localhost:3000` e `http://127.0.0.1:3000` para ferramentas web de desenvolvimento, com `GET` para consultas e `POST` para upload multipart. O Spring responde ao preflight `OPTIONS` para esses métodos e aceita os cabeçalhos `Accept` e `Content-Type`, sem habilitar credenciais CORS.

Para usar outra origem no navegador, sobrescreva `taticanalytics.cors.allowed-origins` com uma lista separada por vírgulas. Use o esquema, o host e, quando não for padrão, a porta da página, sem caminho, barra final ou curingas; portas padrão explícitas (`:80` em `http` e `:443` em `https`) são normalizadas automaticamente para o formato enviado pelos navegadores. Um valor vazio desabilita permissões CORS para outras origens. A lista substitui os padrões e pode ser ajustada sem recompilar.

```powershell
mvn spring-boot:run "-Dspring-boot.run.arguments=--server.address=127.0.0.1 --server.port=18081 --taticanalytics.cors.allowed-origins=http://localhost:5173,http://127.0.0.1:5173"
```

Origens não listadas, métodos diferentes de `GET`/`POST` ou cabeçalhos fora de `Accept`/`Content-Type` no preflight recebem `403 Forbidden` sem `Access-Control-Allow-Origin`, antes mesmo do parsing multipart. Para origens permitidas, o filtro CORS em `/api/v1/analytics/*` preserva os cabeçalhos CORS também nas respostas `413` e `415` (sujeito ao encerramento antecipado de conexão pelo Tomcat em uploads muito acima de `max-swallow-size`).

CORS atua sobre requisições com origem de navegador. O bind restringe quais interfaces recebem conexões, enquanto autenticação e autorização controlam quem pode usar a API. O endpoint de upload continua acessível sem autenticação a clientes HTTP que alcançam o backend, inclusive JavaFX e `curl`. Mantenha a API em loopback para uso local.

## Enviar e selecionar uma partida

A API recebe o [JSON de rastreamento v1](../docs/README.md#tracking-json-v1-contract) no campo multipart `file`. O cliente pode trocar de partida sem reiniciar a API nem compartilhar um diretório com o produtor do arquivo. O servidor grava o arquivo multipart em disco temporário e o `JsonFrameParser` converte um quadro por vez em objetos de domínio. O `MatchStore` publica a partida após validar o documento inteiro e guarda os quadros para as consultas seguintes.

O parser rejeita um segundo campo `frames` no objeto raiz, mesmo se os dois arrays forem válidos. Cada quadro é desserializado e validado antes de avançar para o próximo, e o diagnóstico registra o primeiro erro fatal detectado nessa ordem de leitura. Por exemplo, um timestamp ausente num quadro é reportado antes de uma propriedade inválida no quadro seguinte. A API mantém o mesmo `400 Bad Request` e registra o diagnóstico no servidor.

Em outro terminal PowerShell, ainda na pasta `java_core`, envie um arquivo no campo `file`. O exemplo usa uma partida sintética de dois frames.

```powershell
$api = "http://127.0.0.1:18081/api/v1/analytics"
$upload = curl.exe --fail-with-body -sS -F "file=@src/test/resources/tracking_upload.json" "$api/matches"
$matchId = ($upload | ConvertFrom-Json).matchId

curl.exe "$api/players"
curl.exe "$api/players?matchId=$matchId"
curl.exe "$api/player/81/stats?matchId=$matchId"
curl.exe "$api/possession/players?matchId=$matchId&radius=1"
curl.exe "$api/possession/teams?matchId=$matchId"
curl.exe "$api/player/81/heatmap?matchId=$matchId&rows=1&cols=1"
curl.exe "$api/ball-in-play?matchId=$matchId"
```

`POST /api/v1/analytics/matches` responde `201 Created` com um objeto `{"matchId":"<UUID>"}`. As seis consultas aceitam `matchId` como parâmetro opcional. Ao omitir o parâmetro, a consulta usa a amostra incluída no módulo. Na partida sintética, o jogador 81 percorre 1,5 m, mantém a posse por 0,5 s e `/ball-in-play` retorna `{"ballInPlaySeconds":0.5}`.

| HTTP | Quando ocorre |
| --- | --- |
| `400 Bad Request` | O arquivo contém JSON inválido ou falha na validação do parser (com resposta amigável ao cliente e diagnóstico sanitizado registrado em `WARN` no servidor), ou falta o campo multipart `file`. |
| `404 Not Found` | O `matchId` é vazio, desconhecido ou corresponde a uma partida já removida. |
| `413 Payload Too Large` | O arquivo ou a requisição excede o limite configurado. |
| `415 Unsupported Media Type` | O tipo de conteúdo do envio difere de `multipart/form-data`. |
| `500 Internal Server Error` | Ocorre falha interna de I/O ao ler o upload ou outro erro inesperado no servidor (registrado em `ERROR`). |

O limite padrão é de **640 MiB por arquivo** e **641 MiB por requisição multipart**. Para ajustar esses limites, configure `spring.servlet.multipart.max-file-size` e `spring.servlet.multipart.max-request-size` (por exemplo, `640MB` e `641MB` nas propriedades do Spring Boot). Reserve espaço para os cabeçalhos e demais campos no limite da requisição. Com `spring.servlet.multipart.file-size-threshold=0B`, o servidor grava as partes em disco durante a recepção do multipart, antes de o `MatchStore` iniciar a leitura do JSON.

O `MatchStore` processa um JSON por vez, mas o servidor pode receber vários uploads multipart ao mesmo tempo. Dimensione o diretório temporário (`spring.servlet.multipart.location`) para os arquivos em recepção e os que aguardam processamento. Seis uploads da partida sintética de 486,84 MiB ocupam cerca de 2,85 GiB só em arquivos. Reserve cerca de 3,1 GiB para esse cenário com folga, ou mais de 3,75 GiB para seis arquivos no limite de 640 MiB.

A API mantém as quatro partidas enviadas mais recentemente por instância, além da amostra. Ao atingir a capacidade, o próximo upload válido remove a partida registrada há mais tempo. Durante a leitura de um novo arquivo, os quadros em construção coexistem com as partidas já publicadas. Consultas em andamento também podem manter uma referência a uma partida removida. Um upload rejeitado preserva as partidas já registradas. Os IDs de uploads duram até a remoção da partida ou a reinicialização da instância.

Para manter quatro partidas de 90 minutos com perfil semelhante ao do teste abaixo, configure pelo menos **1,5 GiB de heap** (`-Xmx1536m`). Use **2 GiB** (`-Xmx2g`) para ter folga durante novos uploads e consultas. Os limites multipart restringem bytes recebidos e o `MatchStore` limita a quantidade de partidas, sem um teto de heap para os objetos em construção ou mantidos por consultas. Arquivos com mais quadros ou entidades podem exigir mais heap. A opção `-XX:+ExitOnOutOfMemoryError` encerra a JVM se a memória se esgotar. Ao reiniciar, a API começa sem os uploads anteriores.

O cliente JavaFX aceita arquivos `.json` de até 640 MiB. Seu progresso conta os bytes do arquivo entregues ao cliente HTTP, e o prazo do upload, que inclui o envio e a resposta do servidor, é o prazo base de 60 s mais 1 s por MiB inteiro do arquivo.

### Estatísticas por jogador

`GET /api/v1/analytics/player/{id}/stats` retorna `totalDistance` em metros,
`maxSpeed` em m/s e `maxSpeedKmh` em km/h.

A distância é aproximada. Antes de somar os passos, cada posição vira a média
das posições até 0,1 s antes e depois dela (7 quadros a 30 fps). A janela não
atravessa lacunas de `frame_id` nem paradas e encolhe nas bordas de cada trecho.
Velocidade, posse e mapa de calor usam as posições observadas.

A velocidade máxima sustentada é o
maior valor de deslocamento em linha reta dividido pelo tempo entre os
timestamps. Para cada quadro inicial, a primeira observação que alcança 0,5 s
encerra a janela. A tolerância de 1 ms compensa o arredondamento dos timestamps
do tracking. Todos os quadros da janela precisam ter IDs consecutivos, estar
`IN_PLAY` e conter o mesmo jogador.

Quando não existe uma janela completa, os dois campos de velocidade vêm como
`null` e a distância continua disponível. Uma janela completa com deslocamento
zero pode resultar em velocidade `0`. O CSV deixa a célula `maxSpeed` vazia
quando a medida é indisponível, e o console exibe `unavailable`.

### Limites de upload e clientes HTTP/1.1 (Java 17)

Quando a requisição usa `Transfer-Encoding: chunked`, o tamanho total é desconhecido de início. O servidor só detecta o excesso durante a leitura, ao ultrapassar o limite do arquivo ou da requisição. Até esse ponto, o upload pode consumir banda e ocupar espaço temporário próximo ao limite.

O servidor mantém os limites de multipart e o descarte limitado padrão do Tomcat (`max-swallow-size`) para não drenar corpos ilimitados após rejeitar um upload grande. Por isso, ao rejeitar um arquivo muito acima do limite em HTTP/1.1, o servidor pode encerrar a conexão logo após enviar `413 Payload Too Large`. Em testes locais em loopback, `curl.exe` e `http.client` (Python) leem `413` de forma consistente, mas o `java.net.http.HttpClient` do JDK 17 pode receber `IOException` (com ou sem `expectContinue(true)`) antes de ler o status `413`.

Clientes HTTP — especialmente clientes Java 17 — devem:

1. **Validar o tamanho do arquivo antes do envio**, rejeitando localmente arquivos acima do limite configurado no servidor com mensagem clara ao usuário.
2. **Tratar `IOException` durante o upload** considerando que um encerramento antecipado da conexão pode representar rejeição por tamanho no servidor, evitando depender exclusivamente de receber o status `413` ou usar `expectContinue(true)` como contorno.

### Partida de 90 minutos (TA-126)

O teste local usou 162.000 quadros a 30 fps, 22 jogadores e uma bola por quadro. Onze trilhas da equipe 2 foram substituídas a cada minuto, exercitando IDs densos até 1001 no intervalo da TA-125. O validador do pipeline aprovou o arquivo v1 sem erros ou avisos. O JSON indentado ocupou 486,84 MiB (510.492.334 bytes).

| Operação | Tempo anterior | Pico anterior | Tempo com leitura em fluxo | Pico com leitura em fluxo |
| --- | ---: | ---: | ---: | ---: |
| Leitura, validação e registro | 9,34 s | 776 MiB | 8,28 s | 279 MiB |
| Posse por jogador | 0,250 s | 207 MiB | 0,243 s | 208 MiB |
| Distância do jogador 1 | 0,106 s | 195 MiB | 0,103 s | 195 MiB |
| Mapa de calor do jogador 1 | 0,103 s | 195 MiB | 0,107 s | 195 MiB |

Essas medições usaram `MatchStore.register` e `AnalyticsService` diretamente, sem transferência HTTP, com JDK 17.0.20.1 no Windows, G1, `-Xms128m -Xmx2g` e inferência de paradas desativada. Cada versão foi medida em uma JVM nova. O pico absoluto de heap foi amostrado com `Runtime.totalMemory() - Runtime.freeMemory()` em intervalos de 1 ms. Com a partida carregada, o heap usado após GC foi de cerca de 186 MiB nas duas versões. Posse e mapa de calor totalizaram 5.399,967 s e a distância foi de 1.619,99 m nas duas versões.

Em loopback, com os limites multipart padrão e `-Xmx2g`, cinco uploads sequenciais desse arquivo retornaram `201` em 17,81 a 19,56 s cada, incluindo a transferência e o registro. O primeiro ID retornou `404` após o quinto upload. As quatro partidas restantes devolveram os mesmos resultados nas consultas HTTP, com 737 MiB de heap em uso após GC no processo do servidor.

- **Limite maior e leitura em fluxo.** Mantém o JSON v1 e o multipart existente. Evita manter os DTOs de todos os quadros simultaneamente e comporta a partida sintética com folga no limite de 640 MiB.
- **Gzip.** O arquivo sintético caiu para 13,69 MiB com gzip nível 6. O ganho varia conforme os dados e se limita ao armazenamento e à transferência. Aceitar gzip na API também exigiria um limite de bytes após descompactar, além do limite multipart, e suporte ao formato no cliente. A API atual recebe JSON simples.
- **JSON menos verboso.** Remover espaços e quebras de linha preserva o v1 e reduziu este arquivo para 203,34 MiB. O arquivo ainda excede o limite original de 20 MiB. Remover campos ou representar os quadros de outra forma exigiria revisar o contrato com o produtor e os consumidores.

O limite em bytes controla o tamanho do upload. O heap necessário varia com a densidade de quadros e de entidades. Se a retenção dos quadros se tornar um problema em máquinas com menos memória ou em instâncias com mais partidas, a alternativa é armazenar os quadros em disco em blocos e calcular as consultas sob demanda, preservando o estado entre blocos para posse e distância.

### Confirmação de posse (TA-127)

Para evitar que desvios e passes rasantes contem como troca de posse, `PossessionStrategy` exige que um jogador (ou time, na posse por time) acumule um tempo mínimo com a bola dentro do raio de controle (`MatchConstants.POSSESSION_CONFIRMATION_SECONDS`, padrão provisório de `0.3` s, a ser calibrado com o clipe real).

- **Parâmetro configurável:** tanto `/possession/players` quanto `/possession/teams` aceitam o parâmetro opcional `confirmationSeconds` (número finito `>= 0`; valores negativos ou não finitos retornam `400 Bad Request`). Em Java, `AnalyticsService` oferece sobrecargas com `confirmationSeconds` e `MetricParams.forPossession(radiusMeters, confirmationSeconds)`. O valor `0` reproduz exatamente a troca imediata por quadro.
- **Tempo durante a confirmação:** enquanto um candidato acumula tempo consecutivo (`frameId - previousFrameId == 1`, `Δt > 0`, `IN_PLAY`), o intervalo fica retido em buffer (nem o possuidor anterior nem o candidato não confirmado recebem esse tempo). Se o candidato atingir `confirmationSeconds`, a posse muda, o tempo retido é creditado ao novo possuidor e o evento é emitido na linha do tempo no quadro da confirmação. Se não atingir, o tempo pendente é descartado sem inventar posse.
- **Posse por time:** a contagem usa o `teamId`, então um passe direto entre colegas do mesmo time não reinicia a contagem pendente nem interrompe uma posse confirmada do time.
- **Bola ausente.** Em jogo, o candidato e a posse confirmada são preservados por até `MatchConstants.POSSESSION_MISSING_BALL_TOLERANCE_SECONDS` (0,2 s) desde a última detecção, inclusive no quadro em que a bola reaparece. Intervalos que começam ou terminam sem bola ficam fora dos totais e da confirmação. O primeiro quadro acima da tolerância limpa o estado. Definir a constante como `0` restaura a limpeza na primeira ausência. Com `confirmationSeconds = 0`, vale a limpeza imediata da lógica original.
- **Bola solta.** Se a bola estiver visível e nenhum jogador estiver no raio, a posse e o candidato são limpos imediatamente. O intervalo válido até esse quadro é creditado ao possuidor confirmado se não havia candidato pendente.
- **Jogo parado e descontinuidades.** Com a confirmação ativada, o estado é limpo e o intervalo é descartado quando o jogo sai de `IN_PLAY`, há lacuna de `frameId` ou o delta do timestamp é negativo ou não finito. Um timestamp repetido preserva a continuidade e acrescenta zero segundos. Com `confirmationSeconds = 0`, um jogador no raio pode assumir a posse imediatamente no primeiro quadro após uma lacuna.
- **Observação por time.** Quem usa `PossessionStrategy.perTeam().addObserver(...)` recebe eventos com IDs de jogadores. Uma vez confirmado o time, a troca entre colegas é reportada imediatamente. A confirmação individual do recebedor é aplicada no modo por jogador.
- **Efeito na amostra incluída (`tracking_sample.json`):** na amostra de 30 quadros (0,967 s totais), o jogador 1 fica no raio por 0,434 s (quadros 1–14, antes da bola solta no quadro 15) e o jogador 5 por 0,467 s (quadros 16–30). Com o padrão de `0.3` s, ambos confirmam (jogador 1 no quadro 10 / `0.333` s, perda no quadro 15 / `0.500` s, jogador 5 no quadro 25 / `0.833` s), mantendo os totais de `0.467` s para cada jogador e cada time; `?confirmationSeconds=0` reproduz a linha do tempo imediata (quadros 1, 15 e 16).

### Inferência de paradas (TA-84)

A inferência fica desligada por padrão. Para ativá-la na API, acrescente `--taticanalytics.game-status.inference-enabled=true` aos argumentos do Spring Boot. No console, use o mesmo nome como propriedade do JVM. Em código Java com acesso ao parser, use `new JsonFrameParser(true)`.

```powershell
mvn compile exec:java "-Dexec.mainClass=com.taticanalytics.Main" "-Dtaticanalytics.game-status.inference-enabled=true"
```

`ballInPlaySeconds` soma apenas intervalos positivos e finitos entre frames consecutivos em jogo. As transições de entrada e saída de uma parada também ficam fora da soma. A heurística pode marcar paradas falsas com uma detecção estática ou perder paradas com detecções intermitentes. O JSON v1 não recebe marcações de intervalo entre tempos (`HALF_TIME`) pela API. [Regras e limitações da inferência](../docs/README.md#game-status-inference-ta-84)

## Núcleo como biblioteca (TA-86)

`mvn package` gera, além da API, um JAR comum (`plain JAR`) só com o núcleo de análise.

| Artefato em `target/` | Conteúdo |
| --- | --- |
| `java_core-1.0-SNAPSHOT.jar` | API executável do Spring Boot (`java -jar`), o artefato principal, como antes. |
| `java_core-1.0-SNAPSHOT-core.jar` | Somente os `.class` de `model.*`, `AnalyticsService` (e suas classes internas), `service.event.*`, `service.strategy.*` e `util.MatchConstants`, além dos metadados padrão do Maven em `META-INF/`. |

Ficam fora do JAR do núcleo `Application`, `Main`, o controller, a configuração web, o tratamento de exceções, `MatchStore`, a leitura e exportação de arquivos (`io.*`), `validation.*`, `util.LogSanitizer`, os recursos de aplicação (`application.properties`, `tracking_sample.json`) e o empacotamento do Spring Boot (`BOOT-INF/`, dependências aninhadas, `Start-Class` e `Main-Class`). Quem consome a biblioteca monta a própria lista de `FrameData`; as validações que o parser aplica na leitura não são executadas.

A inferência de paradas fica fora do JAR do núcleo. Os frames começam em `IN_PLAY`, e as métricas respeitam a marcação explícita via `FrameData.setGameStatus` antes do congelamento.

### Decisão

Fazer o corte com uma execução extra do `maven-jar-plugin`, no mesmo módulo. O ganho prático hoje é pequeno, porque o frontend consome a API por HTTP. O ganho é acadêmico: o artefato demonstra que o motor de análise roda sem a API, e a verificação no CI prova a fronteira do JAR (classes incluídas, exclusão de API/Spring Boot/recursos e dependências externas via `jdeps`) além de executar o consumidor independente. O custo é um bloco no `pom.xml`, dois arquivos de exemplo/verificação fora de `src/`, um passo no CI e um JAR de cerca de 28 KB no `mvn package`. O `mvn test` não muda.

A separação em módulos Maven foi descartada por enquanto, pois exigiria um POM pai e mudanças nos caminhos e no CI. Consequências de manter um módulo:

- O compilador não impõe a fronteira. Uma nova dependência do núcleo fora da lista de `includes` do `pom.xml` precisa ser adicionada ali (e a verificação `VerifyCoreJar.java` no CI falha se o bytecode do núcleo referenciar uma classe fora da fronteira).
- Os dois JARs compartilham o mesmo POM, então as coordenadas Maven do núcleo trazem as dependências da API, a menos que o consumidor as exclua.

Revisar a decisão quando houver um segundo consumidor real da biblioteca.

### Gerar e testar

Na pasta `java_core`:

```powershell
mvn clean package
java examples/core-consumer/VerifyCoreJar.java target/java_core-1.0-SNAPSHOT-core.jar target/java_core-1.0-SNAPSHOT.jar
java -cp target/java_core-1.0-SNAPSHOT-core.jar examples/core-consumer/CoreConsumer.java
```

O [verificador de fronteira](examples/core-consumer/VerifyCoreJar.java) confere o inventário de entradas do JAR `core`, valida com `jdeps` que o bytecode depende apenas de `java.base`, classes do próprio núcleo e das anotações opcionais documentadas, e garante que o JAR principal mantém `Start-Class: com.taticanalytics.Application`, `JarLauncher`, recursos da API e classes do núcleo idênticas.

O [exemplo consumidor](examples/core-consumer/CoreConsumer.java) chama o `AnalyticsService` com uma lista de `FrameData` montada em código e termina com `Core JAR consumer: OK`. Ele roda só com o JAR do núcleo no classpath, tanto via execução direta (`java -cp ... CoreConsumer.java`) quanto compilado com `javac -cp target/java_core-1.0-SNAPSHOT-core.jar ...`. O `javac` pode avisar `unknown enum constant Include.ALWAYS`, porque `TrackedEntitySummary` tem anotações do Jackson; adicione `jackson-annotations` ao classpath para remover o aviso. Para serializar esse record com os nomes `team_id` e `frame_count`, adicione `jackson-databind`. A anotação `@Service` é ignorada pela JVM sem Spring; em um consumidor com Spring, registre `AnalyticsService` explicitamente no próprio contexto.

### Consumir pelo Maven

Instale os artefatos no repositório local com `mvn install` e declare o classificador `core` no projeto consumidor. O bloco `<exclusions>` remove as dependências transitivas da API (`spring-boot-starter-web`, Spring MVC, Tomcat), mas o Maven ainda lê o POM compartilhado de `java_core` e resolve o seu POM pai (`spring-boot-starter-parent:3.2.5`) durante a resolução de dependências.

```xml
<dependency>
  <groupId>com.taticanalytics</groupId>
  <artifactId>java_core</artifactId>
  <version>1.0-SNAPSHOT</version>
  <classifier>core</classifier>
  <exclusions>
    <exclusion>
      <groupId>*</groupId>
      <artifactId>*</artifactId>
    </exclusion>
  </exclusions>
</dependency>
<dependency>
  <groupId>com.fasterxml.jackson.core</groupId>
  <artifactId>jackson-annotations</artifactId>
  <version>2.15.4</version>
</dependency>
```

### Contrato e compatibilidade

O classificador `core` entrega as classes listadas na tabela acima, compiladas para Java 17, para quem monta os `FrameData` em código.

- **Exercitado pelo consumidor no CI:** `AnalyticsService` com o construtor sem argumentos, estatísticas de distância e velocidade, posse por jogador e por time com o raio padrão, registro e remoção de um `PossessionTimelineObserver`, mapa de calor de um jogador e listagem de entidades. As entradas são `FrameData` com `Player`, `Ball` e `Referee`.
- **Incluído, mas não exercitado contra o JAR:** os demais membros públicos, como o construtor com estratégias próprias, as sobrecargas com raio e o uso direto de `service.strategy.*`. Os testes do módulo cobrem o código, mas não o consumo pelo classificador.
- **Não suportado:** estender `Entity` fora do projeto ou acessar os campos `protected` dela. Leia os dados por `getId()`, `getX()` e `getY()`. `AnalyticsService.listEntities` reconhece apenas `Player`, `Ball` e `Referee`.
- **Sem garantia:** a versão é `1.0-SNAPSHOT`, sem compatibilidade binária ou de fonte entre builds. Não há promessa sobre uso concorrente de instâncias compartilhadas nem sobre JDKs diferentes do 17. As validações de `io.*` e `validation.*` ficam fora, e o artefato não é publicado em repositório remoto.
