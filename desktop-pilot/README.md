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

O modo de desenvolvimento usa Vite em 14730. Para testar o renderer no navegador, execute `npm.cmd run dev` e inicie separadamente `java -jar src-tauri/resources/spring.jar --server.address=127.0.0.1 --server.port=18780`. Encerre esse Java no terminal ao terminar. No navegador, Vite encaminha apenas o prefixo de API. A janela Tauri consulta os cinco endpoints pelo cliente Rust.

O envio multipart usa o WebView para obter progresso e cancelamento sem ler o arquivo em memória no React. O comando `prepare_upload` inicia ou verifica o Spring local antes do envio. A CSP permite somente o destino loopback adicional `http://127.0.0.1:18780`. O launcher configura CORS no processo Spring que ele inicia para as origens explícitas do WebView Windows e do Vite. O seletor HTML e o arraste usam objetos File fornecidos pelo WebView, sem permissões de leitura de caminhos nem plugins Tauri.

```powershell
npm.cmd run build
cargo fmt --check --manifest-path src-tauri/Cargo.toml
cargo check --locked --manifest-path src-tauri/Cargo.toml
npm.cmd run tauri -- build --no-bundle
```

A última linha gera um executável de produção. Distribua-o com o `spring.jar` ao lado e o Java/WebView2 disponíveis. O piloto tem empacotamento de instalador desativado.

## Dados e apresentação

A janela começa com o `tracking_sample.json` versionado do core. **Importar partida** envia um JSON de até 640 MiB para `POST /api/v1/analytics/matches`. Após confirmação do Spring, todas as telas passam a usar o novo `matchId` nas consultas. Em caso de erro ou cancelamento, a seleção anterior continua ativa. O cancelamento interrompe a espera do cliente. Se o Spring já recebeu o arquivo, ele ainda pode registrar a partida.

O frontend consulta `GET /api/v1/analytics/players`, `/player/{id}/stats` e `/player/{id}/heatmap`. A análise consulta também `/ball-in-play`, `/possession/teams` e `/possession/players`. Aplicar um valor entre 0 e 50 m (limites exclusivos) atualiza as duas consultas de posse. Deixar o campo vazio usa o raio padrão de 2 m, que também é usado pelo cartão de posse no perfil. As telas estão disponíveis em português e inglês. Execute `npm.cmd test` no diretório do piloto.

[Primeira fatia da TA-171](../docs/research/ta171-primeira-fatia.md) · [Capturas da TA-171](evidence/ta171.md) · [Validação da TA-170](evidence/README.md)

## Comparação com JavaFX

| Aspecto | JavaFX medido na TA-142 | Piloto |
| --- | --- | --- |
| Fluxo | Aplicativo com navegação, importação, análise e idiomas | Importação, análise, perfil e ranking em português e inglês |
| Ajuste de janela | Layout, controles e estilos JavaFX | Breakpoints CSS com os mesmos componentes |
| Spring local | Launcher empacotado inicia ou reaproveita servidor | Processo próprio e erro recuperável para porta ocupada |
| Instalação | Imagem de aplicativo com Java e Spring, 112 MiB | Build exige Rust/MSVC. Execução exige Java e WebView2 |
| Tempo e memória | Primeira janela em 1,16–2,81 s. API pronta em 5,37–7,42 s. Working set de 417–423 MiB | Medição comparável pendente em pacote equivalente |

A TA-142 mantém JavaFX como base de entrega. A tela piloto permite avaliar CSS responsivo e a integração nativa com Spring. Uma decisão de migração ainda depende de empacotamento equivalente, cobertura das telas, localização e validação em máquinas limpas.
