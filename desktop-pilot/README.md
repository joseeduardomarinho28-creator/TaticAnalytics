# Piloto desktop · TA-170 e TA-171

Importação e análise de partida, perfil e ranking de jogadores em React e TypeScript, executados no Tauri.

[TA-170 no Linear](https://linear.app/taticanalytics/issue/TA-170/validar-tauri-com-react-e-spring-boot-na-tela-de-analise-do-jogador) · [Pesquisa TA-142](../docs/research/frontend-alternatives-ta142.md)

## Rodar no Windows

Use JDK 17, Maven, Node 22 com npm, Rust stable para Windows MSVC, Visual Studio com **Desenvolvimento para desktop com C++** e Microsoft Edge WebView2. O Java usado vem de `JAVA_HOME` ou do PATH. Execute a partir da raiz do repositório.

```powershell
mvn.cmd -f java_core/pom.xml package
New-Item -ItemType Directory -Force desktop-pilot/src-tauri/resources | Out-Null
Copy-Item java_core/target/java_core-1.0-SNAPSHOT.jar desktop-pilot/src-tauri/resources/spring.jar
Set-Location desktop-pilot
npm.cmd ci
npm.cmd run tauri -- dev
```

A instância Spring é iniciada pela primeira consulta da interface. A janela aguarda a mensagem de prontidão do Tomcat antes de chamar os endpoints. A porta TCP 18780 precisa estar livre. Se estiver ocupada, libere a porta sob sua responsabilidade e acione **Tentar novamente**. O executável usa um Job Object do Windows com encerramento ao fechar o último handle. Fechar a janela encerra o Java que o piloto iniciou.

O modo de desenvolvimento usa Vite em 14730. Para testar no navegador, execute `npm.cmd run dev` e inicie separadamente o Spring com a origem do Vite autorizada. Use um diretório temporário para testar importação e exclusão.

```powershell
$env:TATICANALYTICS_LIBRARY_DIRECTORY = Join-Path ([IO.Path]::GetTempPath()) ("ta179-" + [guid]::NewGuid())
java -jar src-tauri/resources/spring.jar --server.address=127.0.0.1 --server.port=18780 --taticanalytics.cors.allowed-origins=http://127.0.0.1:14730
```

Encerre esse Java ao terminar. Para testar pela janela do Tauri, defina a mesma variável antes de rodar `npm.cmd run tauri -- dev` e deixe a porta 18780 livre para o processo iniciado pelo app. O Vite encaminha apenas `/api/v1/analytics`. O Spring permite `PUT` e `DELETE` por CORS somente na rota de item da biblioteca. O app usa o loopback já autorizado pela CSP.

O envio multipart no Tauri grava os blocos do arquivo em um arquivo temporário em `%TEMP%` (removido ao concluir/cancelar; envios abandonados expiram por inatividade e arquivos órfãos antigos são limpos na inicialização) via backend nativo em Rust (`upload_begin`, `upload_chunk`, `upload_finish`, `upload_cancel`), que autentica o servidor Spring local e transmite o arquivo pela conexão verificada, mantendo progresso e cancelamento durante a leitura e transmissão sem ler o arquivo inteiro em memória no React. Depois que o corpo termina de ser enviado ao Spring, o envio não é mais cancelável: se o servidor confirmar a gravação (`201`), a interface informa que o cancelamento chegou tarde e exibe a partida como salva. A CSP não autoriza `http://127.0.0.1:18780` em `connect-src`: toda comunicação do app com o Spring passa pelos comandos Tauri autenticados em Rust. O seletor HTML e o arraste continuam usando objetos `File` fornecidos pelo WebView, sem permissões de leitura de caminhos nem plugins Tauri.

```powershell
npm.cmd run build
cargo fmt --check --manifest-path src-tauri/Cargo.toml
cargo check --locked --manifest-path src-tauri/Cargo.toml
```

Os comandos acima validam o frontend e o código Rust no fluxo de desenvolvimento (exigindo apenas `spring.jar`). Para gerar o executável e o instalador completo com runtime Java embutido, use o script na seção abaixo.

## Instalador Windows (TA-172)

Execute a partir da raiz do repositório com JDK 17 (com `jlink`), Maven, Node 22 com npm, Rust stable MSVC e Visual Studio com **Desenvolvimento para desktop com C++**:

```powershell
powershell -ExecutionPolicy Bypass -File scripts/build-windows-installer.ps1
```

O script gera `desktop-pilot/src-tauri/target/release/bundle/nsis/TaticAnalytics Pilot_0.1.0_x64-setup.exe` (instalador NSIS por usuário, sem exigir elevação UAC).

- **Conteúdo empacotado**: executável Tauri, bootstrapper do Microsoft Edge WebView2 (`embedBootstrapper`), `spring.jar` (18,96 MiB) e runtime mínimo Java 17 gerado com `jlink` (45,07 MiB descompactado), incluído apenas na configuração de release (`src-tauri/tauri.release.conf.json`) para que `npm run tauri dev` continue exigindo apenas `spring.jar`. Em builds de distribuição, o launcher exige o `jre/bin/java.exe` embutido (não aceita Java externo), passa o caminho absoluto do `spring.jar` e limpa variáveis de ambiente que possam injetar opções no Java ou Spring (`JDK_JAVA_OPTIONS`, `JAVA_TOOL_OPTIONS`, `_JAVA_OPTIONS`, `CLASSPATH`, `SPRING_*`, `SERVER_*`, `MANAGEMENT_*`, `LOGGING_*`, `TATICANALYTICS_CORS_*`).
- **FFmpeg**: não é empacotado; o aplicativo continua funcionando sem ele.
- **Tamanho medido do instalador**: **48,74 MiB** (51.102.950 bytes).
- **Tempo de abertura e sobrecarga medidos** (3 execuções frias em pastas temporárias + 3 execuções quentes): janela visível em **0,29–0,58 s** (frio) / **0,29–0,32 s** (quente); API Spring pronta em **7,65–12,59 s** (frio) / **5,77–7,39 s** (quente); sobrecarga de autenticação por requisição (média de 20 requisições autenticadas vs. standalone): **+0,17 ms/req** (3,07 ms vs. 2,91 ms).
- **Rede, identidade do servidor, chave de sessão e permissões (TA-193 e TA-194)**: o Spring escuta exclusivamente em `127.0.0.1:18780` (nunca `0.0.0.0`). Ao iniciar o processo filho `java.exe`, o Rust gera um segredo aleatório de 32 bytes via CSPRNG do Windows (`BCryptGenRandom`) e o entrega exclusivamente pelo pipe `stdin` do filho (o segredo nunca vai para argumentos, variáveis de ambiente, arquivos ou logs; o WebView nunca vê o segredo). Todas as chamadas da interface (biblioteca, análises, abertura e envio de partidas) e da pasta local passam por comandos Tauri em Rust — `http://127.0.0.1:18780` foi removido da CSP `connect-src`. O Rust mantém a verificação do PID dono da porta via `GetExtendedTcpTable` como defesa em profundidade. Para toda requisição com corpo (`send_multipart` e `send_request` com corpo não vazio), o Rust executa um **novo handshake** na própria conexão TCP keep-alive antes de transmitir qualquer byte do corpo — preservando a garantia da TA-193 de que um listener falso que não repasse o handshake recebe zero bytes do corpo. Para consultas sem corpo (`GET`/`DELETE`), o Rust reutiliza a sessão autenticada (janela local de 4 min, contador monotônico crescente, com uma única tentativa automática de renovação em `401`, apenas para `GET`; `DELETE` e demais métodos nunca são repetidos). A rota `GET /api/v1/handshake?nonce=<client_nonce>` é a única não autenticada, com validação do nonce antes do limite global de 240 req/min e limites de query/corpo, retornando `sessionId`, `serverNonce` e `HMAC-SHA256(segredo, "ta-handshake-v2:" || client_nonce || ":" || server_nonce || ":" || sessionId)`. Após validar a prova em tempo constante, ambos os lados derivam chaves direcionais de 32 bytes com **HKDF-SHA256** (RFC 5869, `salt = client_nonce || server_nonce`, `IKM = segredo`, `info = "ta-session-v1-req:" || sessionId` e `"ta-session-v1-resp:" || sessionId`).
  - **Autenticação por requisição e por resposta**: toda requisição subsequente envia `X-TA-Session`, `X-TA-Counter` (monotônico com janela deslizante anti-replay de 64 posições no servidor), `X-TA-Body-Sha256` e `X-TA-Mac = HMAC-SHA256(req_key, "ta-req-v2\n" || method || "\n" || path_and_query || "\n" || content_type_norm || "\n" || counter || "\n" || body_sha256)`. O filtro `SessionAuthFilter` no Spring rejeita com `401` (corpo vazio, sem detalhes) qualquer requisição sem prova válida quando o modo com segredo está ativo, mantendo o modo standalone (JavaFX e testes existentes) inalterado quando não há segredo no `stdin`. Sessões com requisição em andamento nunca são despejadas por TTL ou limite de 64 sessões, e a chave de resposta é copiada na verificação para garantir assinatura consistente mesmo em envios longos. Na volta, o Spring assina cada resposta em `X-TA-Resp-Mac = HMAC-SHA256(resp_key, "ta-resp-v2\n" || req_mac || "\n" || status || "\n" || resp_body_sha256)`, vinculando a resposta diretamente ao MAC da requisição e verificada em tempo constante pelo Rust antes de entregar os dados ao WebView.
  - **Verificação antes do controller e envios grandes sem buffer em memória (até 640 MiB)**: para requisições não multipart (JSON), o filtro lê o corpo até o limite rígido de 1 MiB (acima disso responde `413` assinado), valida o SHA-256 **antes** de acionar o controller e reapresenta o corpo via `CachedBodyRequestWrapper` — impedindo qualquer efeito colateral com corpo adulterado. Para envios `multipart/form-data` de até 640 MiB, o Rust sanitiza o `filename` da parte para ASCII seguro (`[A-Za-z0-9._-]`; os demais caracteres viram `_`) para evitar divergências de decodificação ISO-8859-1 do Tomcat. O valor sanitizado é o que entra no cabeçalho da parte e no digest/MAC; o nome original **não é transportado** nem aparece nos metadados JSON, porque o servidor não utiliza o `filename` (só o conteúdo e os metadados da partida identificam o arquivo), então dois nomes que difiram apenas por caracteres não ASCII podem coincidir após a sanitização sem efeito prático. O Rust calcula em *streaming* (buffer de 64 KiB, sem carregar o arquivo inteiro em RAM) o SHA-256 das partes ordenadas por bytes UTF-8 do nome (rejeitando nomes duplicados), com prefixos de comprimento de 8 bytes *big-endian* cobrindo `name`, `filename`, `Content-Type` da parte e o conteúdo, e reposiciona o arquivo antes de transmitir; no Spring, o filtro verifica o mesmo digest em *streaming* sobre `request.getParts()` antes de acionar o controller, respondendo `413` assinado se o limite de tamanho for excedido ou `401` se houver divergência.
  - **O que está coberto e riscos residuais**: qualquer processo local sem o segredo é rejeitado (`401`) em todos os endpoints da API; requisições capturadas não podem ser reproduzidas (*replay*) nem adulteradas em método, rota, query, `Content-Type` ou corpo antes de o controller executar; um listener falso que não consiga repassar o handshake não recebe nenhum byte do corpo (requisições com corpo sempre fazem novo handshake antes de enviá-lo); e um *relay* que repasse o handshake não consegue derivar `req_key`/`resp_key`, logo não consegue forjar uma resposta aceita pelo app nem alterar uma requisição sem detecção. **Não coberto**: o tráfego loopback continua em HTTP sem cifragem (confidencialidade) — isso vale também para consultas sem corpo (`GET`/`DELETE`), cuja rota e *query string* ficam visíveis a quem puder ler o tráfego loopback, e que, por reutilizarem a sessão, não passam por novo handshake (um listener falso vê a requisição e um MAC válido daquela sessão, mas não obtém as chaves); portanto um *relay*/MITM transparente que consiga sequestrar a porta `18780` apesar do `GetExtendedTcpTable` (pequena janela TOCTOU) e repassar o handshake ainda observaria a requisição em claro, e em sessões reutilizadas poderia atrasar ou reordenar requisições capturadas dentro da janela de 64 posições; um processo local malicioso ainda pode tentar negação de serviço local na rota de handshake (cota global de 240/min, mitigada pela validação prévia de nonce e reutilização de sessão nas consultas); malware na mesma conta de usuário do Windows pode ler memória de processos do mesmo usuário ou interceptar o `stdin` na inicialização; o upload temporário passa por `%TEMP%` (removido ao concluir/cancelar e na inicialização); a instalação `currentUser` grava no perfil do usuário; e o instalador **não possui assinatura digital de código** (aviso do Windows SmartScreen esperado). O script reproduzível `scripts/benchmark-ta194-session.py` mede o fluxo via `http.client` em Python contra o `java.exe` (não o cliente Rust do Tauri).
  - **Alternativas avaliadas**:
    - *Named pipe* do Windows com ACL restrita ao usuário: eliminaria a superfície TCP, a corrida de porta (TOCTOU) e a necessidade de `GetExtendedTcpTable`, oferecendo isolamento pelo kernel sem tráfego loopback; porém exigiria um conector/servidor customizado fora do Tomcat padrão do `java_core` e adaptadores adicionais para o fluxo standalone e testes. Não foi adotado agora porque HKDF + HMAC bidirecional por requisição/resposta + janela anti-replay + verificação de PID já fecham acesso não autenticado, forjamento, adulteração e *replay* preservando o stack HTTP padrão.
    - *Crates auditadas vs. código manual*: adotamos `hmac`, `hkdf`, `subtle` e `zeroize` em `src-tauri/Cargo.toml` para substituir HMAC manual, comparação em tempo constante e zeragem de memória por implementações amplamente revisadas (com diff reduzido, reutilizando o ecossistema `digest` já presente via `sha2`). Mantivemos o parser HTTP/1.1 estrito próprio em vez de `httparse` porque a validação de enquadramento e conflitos (`Content-Length` duplicado, `Transfer-Encoding` + `Content-Length`, rejeição de `1xx`, limites de tamanho e chunked) continuaria sob responsabilidade da aplicação.
- **Encerramento**: fechar a janela ou encerrar `taticanalytics-pilot.exe` pelo Gerenciador de Tarefas encerra o `java.exe` filho via Windows Job Object (`JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`), sem deixar `java.exe` órfão. Não cobre processos Java externos iniciados manualmente pelo usuário na porta 18780.
- **Atalhos**: a instalação cria atalhos no Menu Iniciar e na Área de Trabalho apontando para `taticanalytics-pilot.exe` com o ícone do aplicativo (`icons/icon.ico`), removidos na desinstalação.
- **Atualização sobre versão anterior (*upgrade-in-place*)**: mantendo o mesmo `identifier` (`com.taticanalytics.pilot`), um instalador de versão superior atualiza a instalação existente sem duplicar a entrada no registro de desinstalação e preserva `~/.taticanalytics`. Verificado instalando `0.1.0`, gerando `0.1.1` com `powershell -ExecutionPolicy Bypass -File scripts/build-windows-installer.ps1 -SkipNpmCi -Version 0.1.1` e instalando sobre o mesmo diretório (`/S /D=`).
- **Desinstalação**: remove a pasta instalada do aplicativo e os atalhos, preservando por padrão os dados do usuário em `~/.taticanalytics` (biblioteca e pasta local).

### Atualização do app instalado e atalhos (TA-214)

Para atualizar o aplicativo instalado a partir da `main` e corrigir os atalhos da Área de Trabalho e do Menu Iniciar:

```powershell
powershell -ExecutionPolicy Bypass -File scripts/atualizar-app.ps1
```

Parâmetros úteis: `-Force` (reconstrói e reinstala mesmo quando o commit já está instalado), `-SkipPull` (pula o `git pull --ff-only`, útil para testes em outra branch) e `-SkipNpmCi` (reaproveita `node_modules` já instalados).

- **O que o script altera**:
  - Antes do pull, verifica que a branch atual é `main`, a árvore de trabalho está limpa e não está à frente ou divergente do upstream; então executa `git pull --ff-only` e lê `desktop-pilot/src-tauri/tauri.conf.json` já atualizado.
  - Compara o `HEAD` com `~/.taticanalytics/installed-commit.txt` e verifica se o executável instalado em `%LOCALAPPDATA%\TaticAnalytics Pilot` e a entrada de desinstalação no registro correspondem; se tudo estiver em dia (e sem `-Force`), avisa que já está atualizado e sai sem reconstruir.
  - Exige histórico completo (recusa clone raso) para que a versão `0.1.<contagem-de-commits>` cresça monotonicamente sem modificar `desktop-pilot/src-tauri/tauri.conf.json`, gera o instalador NSIS e instala silenciosamente em `%LOCALAPPDATA%\TaticAnalytics Pilot` sem elevação.
  - Valida caminhos e *reparse points* antes de remover o atalho `TaticAnalytics Pilot.lnk` quebrado (quando aponta para um `taticanalytics-pilot.exe` inexistente em `orca\acp-temp`) e recria os atalhos **TaticAnalytics Pilot** na Área de Trabalho e no Menu Iniciar apontando para o executável instalado.
  - Grava `~/.taticanalytics/installed-commit.txt` somente após instalação, executável e atalhos verificados.
- **Garantias em caso de falha e recuperação**:
  - Falhas antes do instalador NSIS (verificação do Git, `git pull` ou build) não alteram o aplicativo já instalado nem o commit gravado.
  - Uma falha durante o instalador NSIS pode deixar uma instalação parcial em `%LOCALAPPDATA%\TaticAnalytics Pilot`; uma falha ao recriar atalhos após o NSIS deixa o novo binário instalado sem atualizar `~/.taticanalytics/installed-commit.txt`.
  - Para recuperar de uma instalação parcial, execute novamente `powershell -ExecutionPolicy Bypass -File scripts/atualizar-app.ps1 -Force` ou desinstale por **Aplicativos Instalados** (`uninstall.exe`) e rode o script de novo. Os dados em `~/.taticanalytics` (biblioteca e configurações) são preservados.
- **Como desfazer**: use **Aplicativos Instalados** no Windows para desinstalar **TaticAnalytics Pilot** (ou execute `uninstall.exe` em `%LOCALAPPDATA%\TaticAnalytics Pilot`) e, se quiser forçar uma nova instalação depois, apague `~/.taticanalytics/installed-commit.txt`. Os dados em `~/.taticanalytics` (biblioteca e configurações) são preservados.

## Vídeos da partida

Na importação pelo Tauri, salve o JSON para habilitar a associação opcional dos vídeos Original e Anotado antes de abrir a análise. Na análise, use os seletores para associar, substituir ou remover o arquivo de cada variante pelo diálogo do Windows. O seletor aceita arquivos em unidades locais, inclusive removíveis. O vínculo conserva o caminho original. Se o arquivo mudar de lugar, localize a nova cópia pelo seletor.

O player preserva a posição relativa ao trecho e o estado de reprodução ao alternar variantes. Com o controle de posição em foco, as setas avançam ou voltam cinco segundos. Escape sai da tela cheia. O primeiro quadro do original começa em `(primeiro frame_id − 1) / frame_rate` por padrão. O anotado assume que o trecho começa no segundo zero. A duração estimada é `(último frame_id − primeiro frame_id + 1) / frame_rate`, incluindo lacunas de rastreamento. Ajuste e salve **Início do trecho neste vídeo** individualmente para cada variante se os arquivos tiverem cortes diferentes. O JSON não identifica o ponto de corte de um arquivo escolhido, a posição no relógio da partida ou desvios de velocidade de um vídeo editado. Sem FPS válido, o início padrão é zero e a duração do trecho fica indisponível.

O exportador OpenCV produz MP4 com MPEG-4 Part 2 (`mp4v`). O WebView2 usa a pilha Chromium, cuja lista de codecs não inclui esse formato. Converta uma vez para H.264 antes de selecionar o arquivo. Use este exemplo para gerar um segundo arquivo a partir do export anotado. [Codecs do Chromium](https://www.chromium.org/audio-video/)

```powershell
ffmpeg -i anotado.mp4 -c:v libx264 -pix_fmt yuv420p -c:a aac -movflags +faststart anotado-h264.mp4
```

O Tauri mantém os vínculos em `video-links` no diretório local de dados do aplicativo ou na raiz indicada por `TATICANALYTICS_LIBRARY_DIRECTORY`. A CSP autoriza mídia apenas em `http://match-video.localhost`, protocolo interno do WebView2. Rust registra o caminho após a escolha nativa e resolve os pedidos por ID e variante, com leitura de até 1 MiB por resposta. O diálogo é chamado em Rust, sem permissões de diálogo ou de sistema de arquivos para JavaScript. A API Java entrega apenas os dados de rastreamento e os metadados de tempo.

### Anéis dos jogadores (TA-182)

Sobre o vídeo **Original**, um anel de 1 m de raio no gramado acompanha cada jogador (contínuo no time 1, tracejado no time 2) e abre o cartão do jogador ao clique. Exige a [calibração](../docs/reference/calibration-sidecar-v1.md) importada junto com a partida e o arquivo original verificado, com a mesma resolução e taxa de quadros. O arquivo precisa ser MP4 ou MOV com contagem de quadros igual à do rastreamento e da calibração, sem rotação ou outra transformação de exibição. O app usa os tempos de apresentação do contêiner, inclusive para taxa variável e atraso inicial verificável. O motor de vídeo precisa informar o quadro apresentado (`requestVideoFrameCallback`): o Rust confere o arquivo nas tabelas do contêiner e, se não puder confirmar, os anéis ficam desativados. O vídeo anotado não é coberto pela calibração e não recebe anéis. Quadros ou jogadores sem posição ou calibração ficam sem anel. Partidas importadas antes de a calibração existir precisam ser excluídas e importadas de novo. As posições vêm de `GET /api/v1/analytics/frames?matchId=&from=&to=` (no máximo 300 quadros e 64 entidades por quadro), exposto à interface só pela visão `frames` do comando `analytics`. Evidências sintéticas em [evidence/ta182.md](evidence/ta182.md).

## Pasta local

**Pasta local** lista as exportações do pipeline em `~/.taticanalytics/inbox`. Use **Trocar pasta** para guardar outro diretório pelo seletor do Windows e **Atualizar** para verificar novas exportações. A variável `TATIC_INBOX_DIR` define o diretório inicial quando nenhuma pasta foi escolhida. Se a pasta estiver indisponível, reconecte-a ou use a importação manual.

Uma pasta sem `match.json` aparece como **Pendente**. Depois de conferir o SHA-256 do rastreamento, **Revisar importação** permite confirmar os metadados antes de salvar. O mesmo rastreamento aparece como **Já importado** enquanto sua entrada estiver na biblioteca, inclusive após substituição. Uma impressão digital amostrada ou um nome de arquivo em comum sugere um reprocessamento. Escolha manter as duas partidas ou substituir o rastreamento de uma entrada, preservando os metadados cadastrados.

Os vídeos validados dentro da pasta da exportação aparecem com **Vincular** marcado. Confira as opções antes de importar. Se o original estiver indisponível e a exportação tiver uma impressão digital, escolha uma pasta de vídeos. O app guarda a pasta localmente e repete a busca ao abrir a próxima revisão elegível.

A busca pode ser cancelada e examina até quatro níveis de subpastas, 10 mil entradas e 20 sugestões. Cada sugestão mostra o nome e o caminho. Uma impressão digital amostrada pode coincidir mesmo se os vídeos forem diferentes. Selecione o arquivo para vinculá-lo ao importar ou use **Localizar** depois de salvar.

Os comandos Rust abrem o seletor nativo, lembram a pasta em `inbox-videos-folder.json` e leem somente arquivos de vídeo em unidades locais, ignorando junções e links simbólicos. A busca verifica o tamanho antes de calcular o SHA-256 de até 128 KiB por vídeo. Ao importar, o Rust verifica novamente o caminho e a impressão digital da sugestão escolhida. Os comandos de seleção, busca e cancelamento usam a integração Tauri existente, sem ampliar a CSP nem conceder acesso direto ao sistema de arquivos ou ao seletor no WebView. A biblioteca guarda uma cópia do rastreamento e referências aos vídeos. [Formato da pasta local](../docs/reference/inbox-format-v1.md) · [Verificação e capturas no Windows](evidence/ta189.md)


## Dados e apresentação

A janela abre na **Biblioteca**. A opção **Abrir partida de exemplo** usa o `tracking_sample.json` versionado do core. **Importar partida** salva um JSON de até 640 MiB em `POST /api/v1/analytics/library`, com mandante e visitante obrigatórios e competição opcional. Se o arquivo já existe, o app oferece abrir a partida salva. O cancelamento interrompe a espera do cliente. Se o Spring já recebeu o arquivo, ele ainda pode salvar a partida.

O app reabre uma entrada da biblioteca quando a API perde seu `matchId` após uma reinicialização ou a remoção da memória. Excluir a partida ativa encerra sua sessão de análise e volta à biblioteca. O título usa os nomes cadastrados. Na importação, escolha qual equipe do arquivo corresponde ao mandante ou mantenha **Não sei**. O rastreamento v1 usa os IDs 1 e 2 para os jogadores. Quando a correspondência está definida, a posse, o perfil e o ranking exibem os nomes cadastrados. Use **Definir equipes** na análise ou **Editar metadados** na biblioteca para ajustar a escolha. As entradas antigas começam com **Não sei** e usam **Time 1** e **Time 2** até receberem a correspondência. A ordenação usa a data em que a partida foi adicionada à biblioteca, gravada pelo servidor. Entradas antigas sem data registrada aparecem ao fim em ambas as ordens.

O frontend consulta `GET /api/v1/analytics/players`, `/player/{id}/stats` e `/player/{id}/heatmap`. A análise consulta também `/ball-in-play`, `/possession/teams` e `/possession/players`. Aplicar um valor entre 0 e 50 m (limites exclusivos) atualiza as duas consultas de posse. Deixar o campo vazio usa o raio padrão de 2 m, que também é usado pelo cartão de posse no perfil. As telas estão disponíveis em português e inglês. Execute `npm.cmd test` no diretório do piloto.

[Primeira fatia da TA-171](../docs/research/ta171-primeira-fatia.md) · [Capturas da TA-171](evidence/ta171.md) · [Validação da TA-170](evidence/README.md)

## Comparação com JavaFX

| Aspecto | JavaFX medido na TA-142 | Piloto |
| --- | --- | --- |
| Fluxo | Aplicativo com navegação, importação, análise e idiomas | Importação, análise, perfil e ranking em português e inglês |
| Ajuste de janela | Layout, controles e estilos JavaFX | Breakpoints CSS com os mesmos componentes |
| Spring local | Launcher empacotado inicia ou reaproveita servidor | Processo próprio e erro recuperável para porta ocupada |
| Instalação | Imagem de aplicativo com Java e Spring, 112 MiB | Instalador NSIS de 48,92 MiB com runtime `jlink` (45,07 MiB), Spring e bootstrapper WebView2 (sem assinatura de código) |
| Tempo e memória | Primeira janela em 1,16–2,81 s. API pronta em 5,37–7,42 s. Working set de 417–423 MiB | Janela em 2,81 s; API pronta em 10,27 s (medição fria com instalador NSIS) |

A TA-142 mantém JavaFX como base de entrega. A tela piloto permite avaliar CSS responsivo e a integração nativa com Spring. Uma decisão de migração ainda depende de empacotamento equivalente, cobertura das telas, localização e validação em máquinas limpas.
