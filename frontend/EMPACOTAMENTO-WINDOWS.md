# Empacotar o frontend JavaFX no Windows

## Imagem do aplicativo para Windows

Da raiz do repositório, execute `powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\setup-windows.ps1` para checar os pré-requisitos e gerar a imagem. Use `-Check` para apenas conferir. O setup reaproveita a imagem existente. Para empacotar novamente após alterações no código, mova a imagem ou use o comando de empacotamento direto com outro destino, conforme abaixo.

`-ExecutionPolicy Bypass` vale apenas para o processo do PowerShell iniciado pelo comando. Com `-Models`, o setup usa `%USERPROFILE%\.taticanalytics\models` por padrão. Defina `TATIC_MODELS_DIR` para usar outra pasta fora do repositório.

A instalação via WinGet e o fluxo completo, incluindo o PATH em um novo PowerShell, a criação da `.venv`, o primeiro download do peso e a abertura do executável, ainda não foram validados em um Windows limpo.

A distribuição usa uma **`app-image` para Windows x64** com o frontend JavaFX e o servidor `java_core`.

- **Por que `app-image`:** a pasta gerada incorpora o runtime Java 17 x64 e os módulos JavaFX 21 necessários, evitando instalar JDK, Maven ou configurar `--module-path` na máquina da apresentação.
- **Distribuição:** basta copiar a pasta `TaticAnalytics` inteira. A imagem dispensa WiX, privilégios administrativos e publicação de binários no Git.

## Gerar a imagem

Na máquina de build, use Windows x64, JDK 17 x64 com `jpackage` e Maven no `PATH`. O script usa `JAVA_HOME` quando definido e, na ausência dele, localiza o JDK pelo `jpackage.exe` no `PATH`. O Maven compila, testa e empacota o frontend e o servidor em diretórios de staging isolados (`clean package`). O `jpackage` inclui o runtime Java, os módulos JavaFX para Windows, os dados de locale para português e inglês e o JAR executável em `app\server\TaticAnalyticsServer.jar`.

Execute este comando no PowerShell a partir da raiz do repositório.

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\frontend\package-windows.ps1
```

A imagem fica em `frontend\target\windows-app\TaticAnalytics`. Para gerar outra imagem, mova a pasta anterior ou informe um novo diretório de saída com `-Destination`, por exemplo `-Destination "$env:TEMP\ta105-imagem"` (caminhos com espaços são suportados). O script preserva uma imagem existente no destino padrão mesmo ao gerar novas imagens em outro `-Destination`. Ao chamar o script via `powershell.exe -File`, evite terminar um caminho entre aspas com barra invertida (`\`) por causa da regra de escape de argumentos do Windows; em chamadas diretas no PowerShell (`.\frontend\package-windows.ps1 -Destination ...`), barras finais são normalizadas automaticamente.

`mvn clean` no frontend (sem o perfil de empacotamento) remove `frontend\target` por completo, incluindo a saída padrão `target\windows-app`. Não versione nem publique os binários gerados (`frontend/target/` é ignorado pelo Git).

O script passa `--icon` ao `jpackage` para incorporar a logo 3×3 do app ao `TaticAnalytics.exe`. O arquivo `src/main/resources/images/taticanalytics.ico` reúne as versões de 16, 32, 48 e 256 pixels da logo.

## Iniciar o backend separadamente para desenvolvimento

No host do backend, use um terminal com JDK 17 e Maven e execute este comando na raiz do repositório para restringir a API ao loopback local (`127.0.0.1`):

```powershell
mvn -f java_core/pom.xml spring-boot:run "-Dspring-boot.run.arguments=--server.address=127.0.0.1"
```

O frontend aberto via `mvn javafx:run` usa `http://localhost:8080` por padrão e depende de um servidor iniciado separadamente. Consulte a [política CORS da API](../java_core/README.md#uso-local-e-política-cors) antes de configurar acesso em rede.

## Abrir em um computador Windows x64

Copie a pasta `TaticAnalytics` inteira para o computador de destino (inclusive para caminhos com espaços) e abra `TaticAnalytics.exe`. O app prepara o servidor em segundo plano e abre a Home quando a API está disponível em `http://127.0.0.1:8080`. O app e o servidor usam o Java incluído em `runtime`. A execução dispensa instalação de Java ou Maven.

Se já houver um servidor compatível nessa porta, o app reutiliza o processo e o deixa em execução ao fechar. Em caso de porta ocupada por outro serviço ou falha no início, a janela mostra a causa e permite clicar em **Tentar novamente**. Os registros do servidor iniciado pelo app ficam em `%LOCALAPPDATA%\TaticAnalytics\logs` ou, se essa variável estiver ausente, em `%USERPROFILE%\.taticanalytics\logs`.

No modo com início automático do servidor, a imagem abre uma janela por usuário do Windows. Se você abrir o executável novamente, o app avisa que já existe uma janela e fecha a nova instância.

O servidor criado pelo app encerra quando o processo da interface fecha, inclusive se ele for finalizado à força. O servidor detecta o fechamento de um canal mantido aberto pelo processo da interface. Esse mecanismo depende de a JVM do servidor conseguir executar o monitor e de o Windows fechar o canal. Um app travado que ainda esteja em execução mantém o servidor ativo. O lançador nativo do `jpackage` também pode aparecer como `TaticAnalytics.exe`. Encerrar apenas esse lançador deixa a interface e seu servidor ativos enquanto o processo da janela continuar em execução. Consultas e uploads em andamento são interrompidos no fechamento. Os arquivos temporários do servidor, incluindo uploads incompletos, ficam em `server-tmp` ao lado de `logs`. O app recria essa pasta ao iniciar o próximo servidor embutido, depois que o processo anterior encerra.

Para usar um servidor externo, defina `TATICANALYTICS_API_BASE_URL` antes de abrir a imagem. O app usa esse endereço e pula o início automático. Informe a URL base, sem o sufixo `/api/v1/analytics`.

```powershell
$env:TATICANALYTICS_API_BASE_URL = 'http://127.0.0.1:8080'
& '.\TaticAnalytics\TaticAnalytics.exe'
```

Na Home:

1. Ao abrir, a janela consulta `GET /api/v1/analytics/players` automaticamente em segundo plano (mostrando `Carregando jogadores…`) e preenche o seletor **Jogador** com os jogadores retornados pelo backend (por exemplo, `Jogador 7 (Time 1)`).
2. Selecione um jogador e clique em **Analisar jogador** para abrir a tela **Análise do jogador**.
3. Use **Voltar** para retornar à tela inicial e recarregar a lista.
4. Se o backend estiver inacessível, a Home exibe a mensagem traduzida do erro e o botão **Tentar novamente**; se a partida não tiver jogadores, exibe `Nenhum jogador encontrado nesta partida.`.

## Runtime incorporado, locale e cache do JavaFX

- **Runtime incluído:** além do JavaFX e dos módulos para HTTP, SQL, HTTPS e locale, a imagem inclui os módulos de gerenciamento, JNDI e instrumentação usados pelo servidor. O executável `runtime\bin\java.exe` inicia o JAR do servidor e redireciona a saída para o arquivo de registro.
- **Locale `pt-BR`:** o `jlink` usa `--include-locales=pt,en` para preservar a formatação numérica em português do Brasil (por exemplo, `1.234,5` em vez de `1,234.5`) mantendo o runtime enxuto.
- **Extração de DLLs e cache JavaFX:** como o empacotamento consome os JARs de plataforma do OpenJFX via Maven Central (sem exigir download externo de `jmods`), as DLLs nativas do JavaFX ficam embarcadas no `runtime` e são extraídas na primeira execução para `%USERPROFILE%\.openjfx\cache\<versão>\amd64`. Quando essa pasta não permite escrita, o JavaFX recorre a `%TEMP%\.openjfx_<usuario>`.
- **Impacto em testes e ambientes restritos:** em máquinas de desenvolvimento, um cache pré-existente em `%USERPROFILE%\.openjfx\cache` pode mascarar problemas de extração. Em computadores com políticas corporativas que bloqueiam a execução de DLLs no perfil do usuário ou em `%TEMP%` (como AppLocker ou WDAC), a abertura do aplicativo pode ser impedida mesmo com o runtime incorporado.

## Validação em máquina Windows limpa e independente

A imagem foi validada localmente no Windows com caminho contendo espaços, `PATH` restrito ao sistema e `JAVA_HOME` ausente. O teste cobriu início do servidor, consulta HTTP e encerramento normal e forçado. A validação em um computador Windows x64 independente permanece pendente.

1. Em um computador ou VM Windows 10/11 x64 independente, confirme que não há JDK nem Maven disponíveis (`where.exe java` e `where.exe mvn` não devem retornar executáveis e `$env:JAVA_HOME` deve estar vazio) e que `%USERPROFILE%\.openjfx` não existe previamente.
2. Copie a pasta `TaticAnalytics` gerada para um caminho com espaços (por exemplo, `C:\Teste TaticAnalytics\TaticAnalytics`).
3. Deixe a porta 8080 livre e `TATICANALYTICS_API_BASE_URL` ausente para exercitar o início automático.
4. Abra `TaticAnalytics.exe` e confirme:
   - carregamento automático da lista de jogadores na Home;
   - seleção de um jogador, navegação por **Analisar jogador** e retorno por **Voltar**;
   - ausência de dependência de JDK/Maven externos (os módulos carregados pelo processo `TaticAnalytics` vêm de `TaticAnalytics\runtime`, do sistema Windows e do cache nativo extraído em `%USERPROFILE%\.openjfx\cache` ou `%TEMP%`).
5. Consulte `http://127.0.0.1:8080/api/v1/analytics/players` e confirme com `netstat -ano` que o servidor escuta em `127.0.0.1:8080`. Feche a janela e confirme que a porta fica livre. Abra novamente e repita a verificação após finalizar somente o processo `TaticAnalytics.exe` que possui a janela no Gerenciador de Tarefas.
6. **Restauração após o teste:** remova a pasta `TaticAnalytics` copiada e os registros e o cache criados para o teste.
