# Empacotar o frontend JavaFX no Windows

## Decisão de empacotamento (TA-105)

A decisão adotada para a apresentação é **empacotar o frontend JavaFX como `app-image` para Windows x64** com `jpackage`.

- **Por que `app-image`:** a pasta gerada incorpora o runtime Java 17 x64 e os módulos JavaFX 21 necessários, evitando instalar JDK, Maven ou configurar `--module-path` na máquina da apresentação.
- **Escopo prático:** dispensa ferramentas extras de instalador (como WiX), privilégios administrativos e publicação de binários no Git. Para distribuir, basta copiar a pasta `TaticAnalytics` mantendo o backend desacoplado via HTTP (`TATICANALYTICS_API_BASE_URL`).

## Gerar a imagem

Na máquina de build, use Windows x64, JDK 17 x64 com `jpackage` e Maven no `PATH`. O script usa `JAVA_HOME` quando definido e, na ausência dele, localiza o JDK pelo `jpackage.exe` no `PATH`. O Maven compila e testa o frontend em um diretório de staging isolado (`clean package`), evitando reutilizar arquivos obsoletos de `frontend\target\classes`. O `jpackage` gera uma pasta executável com o runtime Java, os módulos JavaFX para Windows e dados de locale para português e inglês.

Execute este comando no PowerShell a partir da raiz do repositório.

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\frontend\package-windows.ps1
```

A imagem fica em `frontend\target\windows-app\TaticAnalytics`. Para gerar outra imagem, mova a pasta anterior ou informe um novo diretório de saída com `-Destination`, por exemplo `-Destination "$env:TEMP\ta105-imagem"` (caminhos com espaços são suportados). O script preserva uma imagem existente no destino padrão mesmo ao gerar novas imagens em outro `-Destination`. Ao chamar o script via `powershell.exe -File`, evite terminar um caminho entre aspas com barra invertida (`\`) por causa da regra de escape de argumentos do Windows; em chamadas diretas no PowerShell (`.\frontend\package-windows.ps1 -Destination ...`), barras finais são normalizadas automaticamente.

`mvn clean` no frontend (sem o perfil de empacotamento) remove `frontend\target` por completo, incluindo a saída padrão `target\windows-app`. Não versione nem publique os binários gerados (`frontend/target/` é ignorado pelo Git).

O script passa `--icon` ao `jpackage` para incorporar a logo 3×3 do app ao `TaticAnalytics.exe`. O arquivo `src/main/resources/images/taticanalytics.ico` reúne as versões de 16, 32, 48 e 256 pixels da logo.

## Iniciar o backend separadamente

No host do backend, use um terminal com JDK 17 e Maven e execute este comando na raiz do repositório para restringir a API ao loopback local (`127.0.0.1`):

```powershell
mvn -f java_core/pom.xml spring-boot:run "-Dspring-boot.run.arguments=--server.address=127.0.0.1"
```

O endereço padrão do frontend é `http://localhost:8080`. Para usar outro endereço ou porta, defina `TATICANALYTICS_API_BASE_URL` no ambiente que vai iniciar o executável. Informe a URL base, sem o sufixo `/api/v1/analytics`.

> **Aviso de segurança no uso em rede:** atualmente `POST /api/v1/analytics/matches` não possui autenticação e o CORS aceita todas as origens (`*`), conforme documentado em [`java_core/README.md`](../java_core/README.md#uso-local-em-loopback-vs-exposição-da-api). Mantenha `--server.address=127.0.0.1` no uso local e não exponha o backend diretamente em redes compartilhadas ou públicas sem autenticação, proxy reverso e restrição de CORS.

## Abrir em um computador Windows x64

Copie a pasta `TaticAnalytics` inteira para o computador de destino (inclusive para caminhos com espaços) e abra `TaticAnalytics.exe`. O computador precisa acessar o backend para consultar as métricas. O launcher usa o Java incluído na pasta `runtime`, e a execução dispensa instalação de Java ou Maven.

Se o backend estiver em outro endereço ou porta, ajuste a variável e abra a imagem pelo mesmo PowerShell:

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

- **Módulos incluídos:** `--add-modules` adiciona `javafx.controls`, `javafx.fxml`, `java.net.http`, `java.sql`, `jdk.crypto.ec` e `jdk.localedata` (além de suas dependências transitivas no `jlink`, incluindo `javafx.base`, `javafx.graphics`, `java.desktop`, `java.logging`, `java.xml`, `java.scripting`, `java.prefs`, `java.datatransfer`, `java.transaction.xa` e `jdk.unsupported`).
- **Locale `pt-BR`:** o `jlink` usa `--include-locales=pt,en` para preservar a formatação numérica em português do Brasil (por exemplo, `1.234,5` em vez de `1,234.5`) mantendo o runtime enxuto.
- **Extração de DLLs e cache JavaFX:** como o empacotamento consome os JARs de plataforma do OpenJFX via Maven Central (sem exigir download externo de `jmods`), as DLLs nativas do JavaFX ficam embarcadas no `runtime` e são extraídas na primeira execução para `%USERPROFILE%\.openjfx\cache\<versão>\amd64`. Quando essa pasta não permite escrita, o JavaFX recorre a `%TEMP%\.openjfx_<usuario>`.
- **Impacto em testes e ambientes restritos:** em máquinas de desenvolvimento, um cache pré-existente em `%USERPROFILE%\.openjfx\cache` pode mascarar problemas de extração. Em computadores com políticas corporativas que bloqueiam a execução de DLLs no perfil do usuário ou em `%TEMP%` (como AppLocker ou WDAC), a abertura do aplicativo pode ser impedida mesmo com o runtime incorporado.

## Validação em máquina Windows limpa e independente

**Status do aceite:** pendente. A imagem foi validada localmente no Windows com caminho contendo espaços, `PATH` restrito ao sistema (sem Java nem Maven), `JAVA_HOME` ausente e perfil/cache JavaFX temporários, mas a conclusão do critério de máquina limpa requer executar o roteiro abaixo em um computador Windows x64 independente.

1. Em um computador ou VM Windows 10/11 x64 independente, confirme que não há JDK nem Maven disponíveis (`where.exe java` e `where.exe mvn` não devem retornar executáveis e `$env:JAVA_HOME` deve estar vazio) e que `%USERPROFILE%\.openjfx` não existe previamente.
2. Copie a pasta `TaticAnalytics` gerada para um caminho com espaços (por exemplo, `C:\Teste TaticAnalytics\TaticAnalytics`).
3. Garanta que o backend esteja acessível (em loopback local ou em rede privada controlada) e, se não estiver em `http://localhost:8080`, defina `$env:TATICANALYTICS_API_BASE_URL` no PowerShell.
4. Abra `TaticAnalytics.exe` e confirme:
   - carregamento automático da lista de jogadores na Home;
   - seleção de um jogador, navegação por **Analisar jogador** e retorno por **Voltar**;
   - ausência de dependência de JDK/Maven externos (os módulos carregados pelo processo `TaticAnalytics` vêm de `TaticAnalytics\runtime`, do sistema Windows e do cache nativo extraído em `%USERPROFILE%\.openjfx\cache` ou `%TEMP%`).
5. **Restauração após o teste:** feche o aplicativo, remova a pasta `TaticAnalytics` copiada, limpe o cache criado em `%USERPROFILE%\.openjfx\cache` (ou `%TEMP%\.openjfx_*`, se usado) e remova variáveis de ambiente temporárias da sessão (`Remove-Item Env:TATICANALYTICS_API_BASE_URL -ErrorAction SilentlyContinue`).
