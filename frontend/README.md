# Frontend TaticAnalytics

[Project README](../README.md) · [Documentation index](../docs/README.md)

[Executar localmente](#executar) · [Empacotamento para Windows](EMPACOTAMENTO-WINDOWS.md) · [Identidade visual](../docs/reference/identidade-visual.md) · [API do núcleo Java](../docs/README.md#rest-api)

Aplicação desktop JavaFX 21. A janela abre sem o backend, mas a lista de jogadores exige a API em execução.

## Textos da interface e idiomas

Mensagens de carregamento, vazio, erro, validação e envio, bem como os rótulos e
textos de acessibilidade dos layouts, ficam nos catálogos UTF-8 em
[`ui_pt_BR.properties`](src/main/resources/com/taticanalytics/frontend/text/ui_pt_BR.properties)
(português do Brasil, padrão) e
[`ui_en.properties`](src/main/resources/com/taticanalytics/frontend/text/ui_en.properties)
(inglês). O idioma pode ser alternado a qualquer momento pelo botão **EN** / **PT** na barra
superior (`NavBar`), com efeito imediato na tela atual (bloqueado enquanto um envio de partida
estiver em andamento para não cancelar o upload). A troca preserva a partida selecionada, o
jogador selecionado (na Home e na análise), o nível de detalhe do mapa de calor, o raio
personalizado da posse e o arquivo selecionado na tela de envio; a posição de rolagem e a
ordenação manual das tabelas são recriadas com a tela. A escolha é salva de forma atômica em
`preferences.properties` no diretório de dados do usuário (`%LOCALAPPDATA%\TaticAnalytics` no
Windows ou `~/.taticanalytics` nos demais sistemas, sem dados pessoais; sobrescrevível via
`-Dtaticanalytics.preferences.file=...`) e restaurada na próxima execução. Se o arquivo estiver
malformado ou ilegível, o app abre em português sem apagar o arquivo do usuário; se a gravação
falhar por permissão/E/S, a troca continua válida na sessão atual, o aviso é registrado no log
e a preferência anterior permanece para a próxima execução.

Para executar os testes gráficos de navegação e troca de idioma (isolados ou juntos na mesma JVM):

```sh
mvn -B -T 1 -f frontend/pom.xml -DforkCount=1 "-Dtest=LanguageSwitchIT,NavBarIT" test
```

1. Procure uma chave que já expresse o mesmo conceito. Se precisar de uma nova,
   adicione a mesma chave descritiva em `ui_pt_BR.properties` e em `ui_en.properties`
   com o prefixo do painel ou do fluxo.
2. No Java, use `UiText.text("chave")`. Para parâmetros, escreva o padrão com
   `{0}`, `{1}` etc. e passe os argumentos na ordem do `MessageFormat`. Use
   `{0,number,0}` para um identificador numérico sem separador de milhar e
   escreva um apóstrofo literal como `''` em padrões parametrizados.
3. No FXML, use referências `%chave` nas propriedades `text`, `promptText`,
   `accessibleText`, `accessibleHelp` e `title`. Quando carregar um FXML diretamente, passe
   `UiText.resources()` ao `FXMLLoader`. Os arquivos incluídos herdam o
   catálogo do layout que os contém.
4. Nos testes, monte o valor esperado com a chave e os argumentos esperados.
   `mvn test` verifica referências, literais, paridade de chaves entre os dois idiomas e
   argumentos de formatação. Atualize `ui_pt_BR.snapshot.properties` junto com alterações
   intencionais de redação em português.

Os formatos numéricos e símbolos de unidade seguem o `Locale` do idioma ativo (`UiText.locale()`
e `UiText.decimalSeparator()`). Isso inclui tempos, percentuais e limites de arredondamento em
`TeamPossessionSummary`, as medidas em `PlayerStatsController` (`km/h`), a legenda em
`PlayerHeatmapView`, o progresso em `MatchUploadController` e os ordinais (`UiText.formatOrdinal`,
como `1º` / `1st`) e a unidade `m` em `RankingText`. A imagem decorativa `images/maos-notebook.png`
na tela inicial contém uma captura estática ilustrativa em português.

## Pré-requisitos

- JDK 17, versão recomendada e usada como base de compilação do projeto. Aponte `JAVA_HOME` para a instalação do JDK e confirme com `mvn -version` que o Maven está usando Java 17.
- Apache Maven 3.9 disponível no `PATH`.
- Sessão gráfica para abrir a janela e acesso ao Maven Central no primeiro build.

O Maven baixa o JavaFX e as bibliotecas nativas da plataforma. O Scene Builder é opcional e serve para editar telas FXML.

## Executar

Na raiz do repositório, execute o comando abaixo para abrir a janela **TaticAnalytics**.

```sh
cd frontend
mvn clean javafx:run
```

Ao abrir, a tela inicial consulta `GET /api/v1/analytics/players` em segundo plano e lista somente as entidades do tipo `player`, como `Jogador 7 (Time 1)` (ou `Jogador 21 (Time não informado)` quando o time é nulo). Enquanto carrega, exibe `Carregando jogadores…` com o seletor e o botão desabilitados. Partidas sem jogadores mostram `Nenhum jogador encontrado nesta partida.`, e falhas exibem a mensagem do erro com **Tentar novamente**.

Selecione um jogador e clique em **Analisar jogador** para abrir `player-analysis.fxml`. **Jogadores**, na barra superior, abre a mesma tela sem jogador escolhido: ela mostra a lista e pede a escolha. À esquerda fica a lista de jogadores da partida, com o time de cada um; clicar (ou usar as setas) troca o jogador. À direita ficam o cabeçalho, quatro cartões (distância aproximada, velocidade máxima, tempo com a bola e posição no ranking de distância), o mapa de calor e a posse de bola por time e por jogador. Tudo carrega em segundo plano, e sair da tela cancela as consultas. Em janelas estreitas, os painéis se empilham com rolagem.

- **Lista e ranking** reutilizam a carga do [ranking de distância](#ranking-de-distância), uma consulta por vez, para não atrasar a análise do jogador escolhido. A lista é reordenada por distância quando a carga termina. Jogadores sem distância medida mostram `—` e a situação; falhas parciais aparecem acima da lista em uma linha curta (a explicação completa fica no tooltip e no texto de acessibilidade), com **Carregar ranking**. As distâncias já respondidas ficam em memória, por partida (a amostra e cada partida enviada separadas), até o aplicativo fechar: voltar à tela consulta a lista de jogadores e só as distâncias que faltam. Falhas não são guardadas.
- **Tempo com a bola** e a **posse de bola** usam o raio padrão da API (o ajuste de raio continua em **Posse por jogador**). Um jogador que a API não lista na posse mostra `—`, não zero.

- **Estatísticas** consulta `GET /api/v1/analytics/player/{id}/stats` e mostra **Distância aproximada** (em metros inteiros, em `pt-BR`, como na lista de jogadores e no ranking; a ordem usa o valor completo) e **Velocidade máxima** (`km/h`), com a linha de apoio “sustentada por 0,5 s”. Para menos de dois quadros (`frame_count < 2`), exibe `—` com aviso de dados insuficientes sem chamar `/stats`. Se a API retornar velocidade `null`, a tela mostra a distância e exibe `—` no cartão de velocidade, com um aviso de que faltou uma janela contínua de 0,5 s. Uma velocidade medida de zero aparece como `0,0 km/h`. O ranking usa a distância aproximada e pode classificar jogadores com velocidade indisponível.
- **Mapa de calor** consulta `GET /api/v1/analytics/player/{id}/heatmap` e sobrepõe ao campo o tempo acumulado por célula. O controle **Detalhe do mapa** oferece três níveis (**Zonas** `4 × 6`, **Médio** `10 × 15` como padrão e **Detalhado** `20 × 30`), aplicados imediatamente ao selecionar. O campo se ajusta à altura disponível mantendo a proporção `105 × 68 m` para aparecer inteiro sem rolagem em uma janela de `1000 × 780`, enquanto janelas menores continuam utilizáveis com rolagem. Uma grade zerada exibe a mensagem de ausência de tempo registrado no campo.

Os painéis exibem estados de carregamento, conteúdo, vazio e falha. Em caso de falha, **Tentar novamente** repete só a consulta daquele painel. Trocar de jogador cancela as consultas pendentes e atualiza os painéis para a nova seleção. **Início**, na barra superior, cancela as consultas e recarrega a lista na tela inicial. Fechar a janela cancela as consultas e encerra a execução.

Na IDE, importe `frontend/pom.xml` como projeto Maven. Configure o executor Maven da IDE para usar o JDK 17 e execute `clean javafx:run` em uma configuração Maven do módulo `frontend`. O goal `javafx:run` configura os módulos JavaFX no lançamento. O botão **Run** padrão da classe principal exige essa configuração de JavaFX para iniciar a aplicação.

## Estrutura

Os pacotes Java ficam em `src/main/java/com/taticanalytics/frontend/`.

| Pacote | Responsabilidade |
| --- | --- |
| `app` | Entrada JavaFX, troca da raiz FXML da `Scene` e compartilhamento sob demanda do cliente HTTP pelo `SceneManager`. |
| `controller` | O `HomeController` carrega e seleciona jogadores. O `MatchUploadController` seleciona e envia o arquivo de uma partida. O `PlayerAnalysisController` monta a tela do jogador: a lista (`PlayerSidebar`), os cartões, o mapa de calor e a posse (`PossessionOverview`). O `PlayerStatsController` consulta e formata distância aproximada e velocidade máxima em `player-stats.fxml`. |
| `client` | Comunicação HTTP com a API REST (`AnalyticsApiClient`), configuração externalizada (`AnalyticsApiConfig`) e erros reportáveis (`ApiClientException` e `ApiErrorResponse`). |
| `ranking` | Componente do ranking de distância percorrida: carga (`RankingLoader`), ordenação (`DistanceRanking`), textos e controller. Veja [Ranking de distância](#ranking-de-distância). |
| `concurrent` | Execução das chamadas síncronas em tarefas JavaFX e entrega dos resultados na thread da interface. |
| `model` | Tipos que representam os dados recebidos da API pelo frontend (`TrackedEntitySummary`, `PlayerStats` e `HeatmapGrid`). |
| `component` | O `DataStateView` exibe os estados dos painéis e o `PlayerHeatmapView` carrega e desenha o mapa de calor sobre o `FieldCanvas`. `FieldGeometry` define as medidas e `FieldTransform` converte metros em pixels. |

Os arquivos das telas ficam em `src/main/resources/fxml/` e a configuração padrão do cliente HTTP fica em `src/main/resources/application.properties`, ambos carregados do classpath.

Passe o caminho a partir da raiz do classpath, como `sceneManager.show("/fxml/home.fxml")`. A barra inicial é opcional. `sceneManager.show("fxml/home.fxml")` encontra o mesmo arquivo. Para navegar para a tela inicial ou para a análise, use `showHome()`, `showPlayers()` (sem jogador escolhido), `showPlayerAnalysis(id)` ou `showPlayerAnalysis(id, players)`.

## Base visual

- `src/main/resources/css/application.css` é a única folha de estilo: cores (`-ta-*`), tipografia e as classes reutilizáveis `screen-title`, `section-title`, `muted`, `error-text`, `glass-panel`, `page-header`, `stat-card` (com `stat-label` e `stat-value`), `pill`, `team-swatch` (com `team1-swatch` ou `team2-swatch`) e `primary` para o botão principal. Botões sem classe são secundários. O vermelho da marca não é usado em texto pequeno e a cor do time aparece sempre com o nome do time.
- `component/Theme` carrega as fontes, aplica a folha à cena e define o ícone da janela. `component/NavBar` é a barra superior (`<NavBar fx:id="navBar"/>`), conectada pelo `SceneManager`: **Início**, **Jogadores**, **Ranking**, **Posse de bola** (abre a posse por time; a posse por jogador continua na tela inicial) e **Enviar partida**. Ao trocar de tela, o foco vai para o primeiro controle do conteúdo (**Cancelar** do ranking e **Voltar para a partida de amostra** dos painéis ficam de fora) ou, se não houver nenhum disponível, para o item atual da barra; a tela inicial de uma partida enviada mantém o foco no nome da partida. Teste de janela: `mvn -f frontend/pom.xml "-Dtest=NavBarIT" test`. `component/Logo` e `component/Icon` desenham a marca e os ícones.
- `fonts/` traz instâncias estáticas de Oswald (600 e 700) e Inter Tight (400, 500, 600 e 700), geradas com `fontTools.varLib.instancer` (`updateFontNames=True`) a partir das fontes variáveis de [google/fonts](https://github.com/google/fonts/tree/0563c9ef06e118672be21b6b403b34676762d00a/ofl), com as licenças OFL. Os pesos 500 e 600 são famílias próprias no CSS (`"Inter Tight Medium"`, `"Inter Tight SemiBold"`, `"Oswald SemiBold"`).
- Os ícones são do [Phosphor](https://github.com/phosphor-icons/core) (MIT, `icons/LICENSE-Phosphor.txt`). `images/estadio-escuro.jpg` é o fundo do estádio, já desfocado e escurecido. A imagem foi gerada pela ferramenta de IA de imagem do Canva a pedido do autor do projeto, sem marcas nem pessoas identificáveis.
- `images/maos-notebook.png`, da tela inicial, junta duas imagens: as mãos segurando o notebook, geradas pela ferramenta de IA de imagem do Canva a pedido do autor do projeto, e, na área transparente da tela, a maquete aprovada da tela do jogador (dados ilustrativos). O conjunto foi recortado e reduzido para 1440 × 730. `component/HomeShowcase` desenha a imagem sobre a marca d'água e a esconde quando falta altura; os cartões inclinados aparecem a partir de 1100 px de largura.

## Componente do campo

`FieldCanvas` desenha um campo de 105 × 68 m com contorno, linha do meio, círculo central, grandes e pequenas áreas e marcas de pênalti, nas medidas da [Law 1 da IFAB](https://www.theifab.com/laws/latest/the-field-of-play/). Ele usa a mesma escala nos dois eixos, fica centralizado e é redesenhado quando o tamanho muda. O painel de mapa de calor usa esse componente na tela de análise do jogador.

```java
FieldCanvas field = new FieldCanvas();
VBox.setVgrow(field, Priority.ALWAYS);
root.getChildren().add(field);
```

Para sobrepor dados, obtenha a conversão atual com `field.fieldTransform()` (vazia enquanto não houver espaço) e recalcule-a quando o componente mudar de tamanho. As coordenadas devolvidas são locais ao `FieldCanvas`.

| Entrada | Origem e sentido do y | Método |
| --- | --- | --- |
| Tracking (contrato TA-50) | Canto superior esquerdo, y para baixo | `fromTracking(x, y)` |
| Célula de heatmap | Linha 0 no topo, coluna 0 à esquerda | `heatmapCell(rows, cols, row, col)` |
| Cartesiana (TA-97) | Canto inferior esquerdo, y para cima | `fromCartesian(x, yUp)` |

Dados de tracking e heatmap não devem ser invertidos antes da conversão nem passar por `fromCartesian`: o resultado ficaria espelhado na vertical.

```java
field.fieldTransform().ifPresent(transform -> {
    Point2D player = transform.fromTracking(10.0, 5.0);                 // perto do topo
    Rectangle2D cell = transform.heatmapCell(10, 15, 0, 0);             // canto superior esquerdo
    Point2D cartesian = transform.fromCartesian(10.0, 5.0);             // perto da base
});
```

O desenho não inclui meias-luas, arcos de canto, marca central nem gols. Os traços usam as coordenadas nominais como eixo central (aproximação de apresentação em relação à medição pela borda externa da IFAB), e linhas e marcas mantêm espessura mínima em pixels para continuarem visíveis em tamanhos reduzidos.

Para evitar marcações sobrepostas em tamanhos impraticáveis sem distorcer a geometria, `FieldCanvas` exige escala mínima de `0,75 px/m` (cerca de `103 × 75 px` sem insets, considerando a margem de `12 px` em cada lado; abaixo de `24 px` em qualquer eixo não há área útil interna). Abaixo desse limite, o componente pinta apenas o gramado e `fieldTransform()` devolve `Optional.empty()`. Para recortar futuras camadas de sobreposição ao campo, use `transform.fromTracking(FieldGeometry.BOUNDARY)`.

## Configuração do cliente HTTP

O cliente `AnalyticsApiClient` reutiliza uma única instância de `java.net.http.HttpClient`, aplica timeouts explícitos de conexão e requisição e consome os cinco endpoints REST em `/api/v1/analytics`:

- `GET /api/v1/analytics/players` (`listEntities()`)
- `GET /api/v1/analytics/player/{id}/stats` (`getPlayerStats(int)`)
- `GET /api/v1/analytics/possession/players` (`getPossessionPerPlayer()` / `getPossessionPerPlayer(Double)`)
- `GET /api/v1/analytics/possession/teams` (`getPossessionPerTeam()` / `getPossessionPerTeam(Double)`)
- `GET /api/v1/analytics/player/{id}/heatmap` (`getPlayerHeatmap(int)` / `getPlayerHeatmap(int, Integer, Integer, Double, Double)`)

Parâmetros de query opcionais (`radius`, `rows`, `cols`, `fieldWidth` e `fieldHeight`) só são enviados quando informados (não nulos). As chamadas são síncronas e lançam `ApiClientException` com classificação de erro (`HTTP_ERROR`, `TIMEOUT`, `CONNECTION_ERROR`, `TRANSPORT_ERROR`, `DESERIALIZATION_ERROR` ou `INTERRUPTED`), status HTTP e corpo de erro estruturado (`ApiErrorResponse`) quando disponível.

Os valores padrão ficam em `frontend/src/main/resources/application.properties`:

| Propriedade (`application.properties` / `-D`) | Variável de ambiente | Padrão | Descrição |
| --- | --- | --- | --- |
| `taticanalytics.api.base-url` | `TATICANALYTICS_API_BASE_URL` | `http://localhost:8080` | URL base do servidor da API (sem `/api/v1/analytics`; barras finais são normalizadas). |
| `taticanalytics.api.connect-timeout-ms` | `TATICANALYTICS_API_CONNECT_TIMEOUT_MS` | `5000` | Timeout de conexão HTTP em milissegundos (inteiro positivo). |
| `taticanalytics.api.request-timeout-ms` | `TATICANALYTICS_API_REQUEST_TIMEOUT_MS` | `10000` | Timeout das consultas (GET) em milissegundos (inteiro positivo). |
| `taticanalytics.api.upload-timeout-ms` | `TATICANALYTICS_API_UPLOAD_TIMEOUT_MS` | `60000` | Prazo base do upload de partida, em milissegundos (inteiro positivo). O prazo total, que cobre envio, processamento no Core e recebimento da resposta, soma a ele 1 s por MiB inteiro do arquivo. |

### Precedência de override

`AnalyticsApiConfig.load()` resolve cada configuração nesta ordem (da maior para a menor prioridade):

1. Propriedade de sistema da JVM (`-Dtaticanalytics.api.base-url=...`).
2. Variável de ambiente (`TATICANALYTICS_API_BASE_URL=...`).
3. Arquivo `src/main/resources/application.properties` no classpath.
4. Valores padrão embutidos em `AnalyticsApiConfig`.

Valores em branco na propriedade de sistema ou na variável de ambiente são ignorados e caem para o nível seguinte. Valores não vazios inválidos (esquema fora de `http`/`https`, URL malformada, porta explícita fora da faixa `1..65535` ou timeout menor ou igual a zero) falham imediatamente com `IllegalArgumentException`, indicando na mensagem a origem (`propriedade de sistema`, `variável de ambiente` ou `application.properties`). Quando a porta não é informada na URL, a porta padrão do esquema (`80` para `http`, `443` para `https`) é preservada.

Ao executar a aplicação com `mvn javafx:run`, use **variáveis de ambiente** para sobrescrever a configuração: o `javafx-maven-plugin` (`0.0.8`) inicia a aplicação JavaFX em uma JVM filha que herda o ambiente, mas **não encaminha** flags `-Dtaticanalytics.api.*` passadas ao processo do Maven (`mvn javafx:run -Dtaticanalytics.api.base-url=...` é ignorado pela JVM da aplicação).

Comandos reproduzíveis a partir da raiz do repositório para sobrescrever via variável de ambiente no `mvn javafx:run`:

```powershell
# PowerShell (execute a partir da raiz do repositório)
Push-Location frontend
$env:TATICANALYTICS_API_BASE_URL = "http://localhost:8081"
$env:TATICANALYTICS_API_CONNECT_TIMEOUT_MS = "3000"
$env:TATICANALYTICS_API_REQUEST_TIMEOUT_MS = "8000"
mvn clean javafx:run
Pop-Location
# Opcional: remova o override da sessão atual ao terminar
Remove-Item Env:TATICANALYTICS_API_BASE_URL, Env:TATICANALYTICS_API_CONNECT_TIMEOUT_MS, Env:TATICANALYTICS_API_REQUEST_TIMEOUT_MS
```

```sh
# Bash / zsh (execute a partir da raiz do repositório)
(cd frontend && \
  TATICANALYTICS_API_BASE_URL=http://localhost:8081 \
  TATICANALYTICS_API_CONNECT_TIMEOUT_MS=3000 \
  TATICANALYTICS_API_REQUEST_TIMEOUT_MS=8000 \
  mvn clean javafx:run)
```

As propriedades de sistema (`-Dtaticanalytics.api.base-url=http://localhost:8081`) têm precedência sobre variáveis de ambiente quando passadas diretamente à JVM da aplicação (por exemplo, em execuções `java` diretas ou testes), e também é possível construir `AnalyticsApiConfig.of("http://localhost:8081")` programaticamente.

### Upload de partida

`uploadMatch(Path, UploadProgress)` envia um arquivo `.json` de até 640 MiB (671.088.640 bytes, o limite padrão por arquivo do Java Core) em `POST /api/v1/analytics/matches` e devolve o `matchId` da resposta 201, que precisa ser um UUID no formato 8-4-4-4-12; outro valor gera `DESERIALIZATION_ERROR`. A chamada é bloqueante: execute-a fora da JavaFX Application Thread e interrompa a thread chamadora para cancelar. O progresso conta os bytes do arquivo entregues ao cliente HTTP; chegar a 100% não confirma recepção nem processamento pelo servidor. Mantenha o arquivo estável até o método retornar.

O arquivo é lido em blocos, na validação e no envio, sem ser carregado inteiro na memória. O prazo do envio é o prazo base (`upload-timeout-ms`, 60 s por padrão) mais 1 s por MiB inteiro do arquivo: 700 s para 640 MiB. Em conexões que não sustentem esse ritmo, aumente o prazo base. A validação local acontece antes de o prazo começar a contar.

Não há retry automático. Timeout, cancelamento ou falha sem resposta **não garantem que o servidor deixou de registrar a partida**: ele pode já tê-la registrado ou ainda registrá-la. Repetir o envio pode criar uma duplicata e remover uma partida mais antiga do armazenamento do Core.

Falhas locais lançam `UploadValidationException` (`INVALID_FILE`, `FILE_TOO_LARGE` ou `FILE_CHANGED`). Quando há evidência de alteração ou erro de leitura durante o envio, a causa original é preservada; exceções do callback de progresso são propagadas como vieram. A detecção de alteração compara tamanho e data de modificação antes do envio e o tamanho durante a leitura, portanto uma reescrita de mesmo tamanho durante o envio pode passar despercebida. As demais falhas de E/S continuam como `ApiClientException`; um `TRANSPORT_ERROR` sem status não indica, nem descarta, excesso de tamanho no servidor.

### Tela de envio de partida

**Enviar partida**, na tela inicial, abre `match-upload.fxml` (`MatchUploadController`, ou `SceneManager.showMatchUpload()`). O `FileChooser` filtra `*.json`; formato e tamanho são validados pelo cliente antes de qualquer requisição. O envio roda fora da JavaFX Application Thread, com progresso dos bytes entregues ao cliente HTTP e, depois disso, espera indeterminada pela confirmação. Durante o envio, a saída é por **Cancelar envio**, que avisa que a partida ainda pode ser registrada; fechar a janela ou trocar a raiz da cena também cancela. Não há retry automático. Em janelas baixas, a tela ganha rolagem vertical para manter os avisos acessíveis; a barra superior fica desabilitada durante o envio.

Após uma resposta 201 válida, o dashboard abre automaticamente na partida enviada e o seletor recebe o foco quando os jogadores chegam. Se a abertura falhar, **Abrir dashboard** tenta abrir a partida confirmada e **Início** retorna à seleção anterior. A tela inicial, a análise do jogador e os demais painéis identificam a partida pelo nome do arquivo. Na tela inicial, o código da partida aparece abaixo do nome e recebe foco pelo teclado. Nos demais painéis, o código fica no tooltip e no texto auxiliar de acessibilidade. No ranking de distância, o tooltip também mostra o nome completo quando o cabeçalho o abrevia. As consultas usam o `matchId` da partida selecionada. **Abrir a amostra**, na tela inicial, e **Voltar para a partida de amostra**, nos demais painéis, trocam a seleção e cancelam as consultas anteriores. Quando a amostra já está aberta, **Abrir a amostra** rola até o seletor de jogador e leva o foco a ele. Em janelas baixas, a tela inicial ganha rolagem vertical.

O Core mantém até quatro partidas enviadas em memória. Uma partida desconhecida, removida ou perdida após reiniciar o servidor retorna HTTP 404. A interface indica que é preciso enviar o arquivo novamente ou voltar para a amostra. Os painéis **Posse por jogador**, **Posse por time** e **Ranking de distância** são acessíveis a partir da tela inicial via `SceneManager` (`showPlayerPossession()`, `showTeamPossession()` e `showDistanceRanking()`), usam o mesmo `matchId` selecionado, têm a barra superior e oferecem **Voltar para a partida de amostra**.

```sh
mvn -f frontend/pom.xml "-Dtest=MatchUploadViewIT" test
```

O teste abre uma janela JavaFX contra um stub em loopback; rode-o em uma sessão gráfica de teste, em uma invocação própria do Maven. Cobre navegação, rejeições locais, progresso, disparo repetido, falhas, cancelamento, resultados já enfileirados, fechamento da janela e prazo do envio. Com `"-Dta101.evidence-dir=<pasta>"`, ele grava capturas PNG da tela.

`MatchUploadLayoutIT` (`"-Dtest=MatchUploadLayoutIT"`, nas mesmas condições) mede a tela com um nome de arquivo longo e o aviso de cancelamento em 320×240, 260×220, 320×300 e 800×600: textos e botões sem corte e **Início** alcançável.

Execute cada classe de janela em sua própria invocação Maven, em uma sessão gráfica de teste.

```sh
mvn -f frontend/pom.xml "-Dtest=DashboardNavigationIT" test
mvn -f frontend/pom.xml "-Dtest=MatchDashboardViewIT" test
mvn -f frontend/pom.xml "-Dtest=PanelNavigationIT" test
```

`DashboardNavigationIT` verifica o foco, a rolagem da Home e a recuperação do HTTP 404 na Home e na análise. `MatchDashboardViewIT` verifica a transição automática, o cancelamento, a saída com uma resposta enfileirada e a recuperação de falha de navegação contra um stub em loopback. Com `"-DmatchDashboard.test.backend.url=http://127.0.0.1:<porta>"`, ele também verifica os dados da partida enviada e a volta para a amostra após expulsão. `PanelNavigationIT` verifica a navegação da tela inicial para **Posse por jogador**, **Posse por time** e **Ranking de distância** (amostra, partida enviada, retry local, cancelamento ao voltar, HTTP 404 e janelas pequenas); com `"-DpanelNavigation.test.backend.url=http://127.0.0.1:<porta>"`, exercita os três painéis contra um Core descartável. Use uma instância descartável do Core, pois o cenário registra partidas adicionais.

### Mensagens de erro e validação com o backend

Use `ApiErrorTranslator.report(erro)` uma vez no ponto em que a falha é tratada. O método devolve a mensagem para a interface e registra no console o status, a origem, a rota sem valores de parâmetros e os primeiros frames das exceções, quando disponíveis. `userMessage(erro)` devolve o mesmo texto sem registrar outra ocorrência. O tradutor preserva o detalhe das validações conhecidas do backend para HTTP 400 e usa mensagens padrão para os demais detalhes recebidos.

Execute `mvn -f frontend/pom.xml clean test` na raiz do repositório com o JDK 17 para rodar os testes que usam stubs. Para incluir a validação opt-in contra o Java core, inicie uma instância local em outro terminal, também a partir da raiz.

```sh
mvn -f java_core/pom.xml spring-boot:run "-Dspring-boot.run.arguments=--server.address=127.0.0.1 --server.port=18091"
```

Depois que o Java core iniciar, rode a suíte do frontend.

```sh
mvn -f frontend/pom.xml clean test "-Dta91.backend-url=http://127.0.0.1:18091"
```

A validação real cobre HTTP 400 para raio inválido, grade inválida e ID não numérico, além de HTTP 200 com distância zero e velocidade indisponível para um ID inexistente na amostra. O caso HTTP 404 é exercitado por um stub local. Encerre a instância do Java core com Ctrl+C após os testes.

## Ranking de distância

`src/main/resources/fxml/ranking/distance-ranking.fxml` (controller `com.taticanalytics.frontend.ranking.DistanceRankingController`) é um painel reutilizável, carregado diretamente ou por `fx:include` e acessível pelo dashboard em `distance-ranking-screen.fxml` (`SceneManager.showDistanceRanking()`). Quando usado isoladamente, nada é consultado até o usuário clicar em **Carregar ranking** ou o hospedeiro chamar `load()`; pela tela do dashboard, o carregamento inicia ao exibir a tela usando o cliente da partida selecionada. Cancelar, ocultar o painel ou fechar a janela descarta a carga pendente.

A distância é aproximada (o Core suaviza as posições em 0,2 s), e a interface avisa isso no cartão do jogador, na lista de jogadores e no ranking.

A tabela fica dentro do `DataStateView` `rankingState`, e o controller define a ação de **Tentar novamente** em Java com `setOnRetry`:

| Situação | Estado exibido |
| --- | --- |
| Antes da primeira carga ou após cancelar | Conteúdo, com a tabela vazia. |
| Lista ou estatísticas em andamento | Carregamento, com a barra de progresso acima e sem o indicador giratório. |
| Lista sem jogadores | Vazio. |
| Falha na lista de jogadores (exceto HTTP 404 de partida enviada) | Falha, com **Tentar novamente**, que refaz a carga do ranking. |
| Falha em parte ou em todas as estatísticas (exceto HTTP 404 de partida enviada) | Conteúdo: os jogadores afetados aparecem como `Falha ao carregar` e sem posição. O resumo informa a quantidade e a primeira causa (só ela é registrada no console), e **Carregar ranking** repete a carga inteira. |
| Partida enviada indisponível (HTTP 404 na lista ou em qualquer estatística) | Falha, sem **Tentar novamente**, tabela limpa e **Carregar ranking** desabilitado; as estatísticas pendentes são interrompidas. |

Quando a altura é insuficiente, o painel ganha rolagem vertical. No estado de falha, ele rola o necessário para mostrar a mensagem e, quando presente, **Tentar novamente**.

O teste de janela usa um servidor local de loopback. Rode-o a partir da raiz do clone, em uma sessão gráfica de teste e em uma invocação própria do Maven. Acrescente `"-Dta99.snapshot-dir=<pasta temporária>"` para salvar PNGs. A abertura desse FXML no Scene Builder não foi verificada.

```sh
mvn -f frontend/pom.xml "-Dtest=DistanceRankingViewIT" test
```

## Abrir o FXML no Scene Builder

1. Use o [Scene Builder 21.0.0 da Gluon](https://github.com/gluonhq/scenebuilder/releases/tag/21.0.0), a versão testada com o FXML do frontend.
2. Selecione **File → Open** e abra `frontend/src/main/resources/fxml/home.fxml` (ou `player-analysis.fxml` para a tela de análise).
3. No painel **Document**, expanda **Controller** e confira a classe `com.taticanalytics.frontend.controller.HomeController`.
4. Selecione o `ComboBox` e confira `playerSelector` no campo **fx:id** da seção **Code** do Inspector.
5. Selecione o botão **Analisar jogador** e confira o vínculo de **On Action** com `handleAnalyze` na mesma seção. No FXML, esse vínculo aparece como `onAction="#handleAnalyze"`.
6. Na tela inicial, confira o `DataStateView` `playersState`, que envolve o seletor e o botão **Analisar jogador**. O controller configura **Tentar novamente** para recarregar a lista de jogadores. Em `player-analysis.fxml`, confira `PlayerAnalysisController`, `playerLabel`, `sidebar` (`PlayerSidebar`), `possession` (`PossessionOverview`), `statusLabel`, a barra `navBar` (`NavBar`), o painel incluído `player-stats.fxml` e `playerHeatmap` (`PlayerHeatmapView`, definido em `player-heatmap.fxml`).
7. Confira `statsState`, `distanceValue`, `speedValue` e `statsNote` em `player-stats.fxml`. `statsState` e o estado do heatmap (`heatmapDataState` no CSS) são controles `DataStateView`. Os painéis vinculam **Tentar novamente** em Java com `setOnRetry`. A abertura dos controles próprios no Scene Builder não foi verificada. Se as classes não forem resolvidas, gere o JAR do frontend e tente importá-lo em **JAR/FXML Manager**.

## Verificar a consulta em segundo plano

Execute a partir da raiz do clone com JDK 17 e Maven. Os comandos com `-Dtest=…IT` abrem janelas JavaFX e devem rodar em uma sessão gráfica de teste para preservar o foco da sessão de trabalho.

```sh
mvn -version
mvn -f frontend/pom.xml clean test
mvn -f frontend/pom.xml "-Dtest=HomeQueryIT" test
mvn -f frontend/pom.xml "-Dtest=PlayerStatsPanelIT" test
mvn -f frontend/pom.xml "-Dtest=PlayerHeatmapViewIT" test
mvn -f frontend/pom.xml "-Dtest=PlayerScreenIT" test
```

Rode uma classe de teste de janela por invocação do Maven.

O `HomeQueryIT` usa portas de loopback escolhidas pelo sistema. Cobre configuração inválida com nova tentativa após correção, servidor indisponível com quebra de linha da mensagem, HTTP 503 com nova tentativa, timeout de resposta com recuperação em nova tentativa, partida sem jogadores (lista vazia ou sem entidades `player`), filtragem e rótulos no `ComboBox`, preservação do prompt ao reexibir a Home após seleção, seleção, navegação para a análise e retorno reutilizando o cliente HTTP do `SceneManager`, painel de estatísticas na análise (formatação em `pt-BR` de `m` e `km/h`, troca de jogador com rótulo de time, dados insuficientes com `frame_count < 2`, aviso de zero ambíguo, nova tentativa após HTTP 503, cancelamento ao trocar de jogador ou voltar e legibilidade em janelas estreitas e baixas), cancelamento da consulta pendente ao fechar a janela ou trocar de tela, e descarte de callbacks já enfileirados (sucesso e erro) após cancelamento.

Acrescente `"-DqueryState.test.evidence.dir=<pasta temporária>"` ao executar `HomeQueryIT` para capturar os quatro estados ou `DashboardNavigationIT` para capturar o erro de partida indisponível em janelas pequenas e a ação **Tentar novamente** após um HTTP 503 em 320 × 240.

O `PlayerStatsPanelIT` cobre os estados de carregamento, dados, vazio e falha do painel de estatísticas, a nova tentativa que repete apenas a consulta de estatísticas, o foco do teclado, a falha em 300 px de largura, o cancelamento ao ocultar a janela e o descarte de respostas obsoletas. Acrescente `"-DplayerStats.test.evidence.dir=<pasta temporária>"` para salvar um PNG de cada estado.

O `PlayerHeatmapViewIT` cobre os estados do mapa, a troca de jogador pelo seletor, a mudança da grade, a renderização e a legenda, a nova tentativa independente das estatísticas e o cancelamento de consultas. Use `"-Dheatmap.test.evidence.dir=<pasta temporária>"` para salvar PNGs e `"-Dheatmap.test.backend.url=http://127.0.0.1:18091"` para incluir o cenário com o Java core e os dados de amostra.

## Gerar o JAR

Em `frontend`, execute `mvn package` para gerar `target/frontend-1.0-SNAPSHOT.jar`. Esse JAR fino contém as classes e os recursos FXML do projeto e é gerado sem as dependências JavaFX, os componentes nativos e a entrada `Main-Class` no manifesto.

Para distribuir e executar o frontend no Windows x64 sem depender de JDK ou Maven instalados (decisão adotada na TA-105 para a apresentação), gere o `app-image` com runtime Java 17 e JavaFX incorporados seguindo [EMPACOTAMENTO-WINDOWS.md](EMPACOTAMENTO-WINDOWS.md).
