# Piloto desktop · TA-170

Uma tela de análise por jogador em React e TypeScript, aberta pelo Tauri no Windows. O Spring calcula as métricas e entrega a grade de permanência da partida incluída no JAR. O piloto mostra a distância, a velocidade máxima, a presença em quadros e o tempo por zona.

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

O modo de desenvolvimento usa Vite em 14730. Para testar o renderer no navegador, execute `npm.cmd run dev` e inicie separadamente `java -jar src-tauri/resources/spring.jar --server.address=127.0.0.1 --server.port=18780`. Encerre esse Java no terminal ao terminar. No navegador, Vite encaminha apenas o prefixo de API. A janela Tauri usa um comando com três consultas permitidas e um cliente HTTP loopback.

```powershell
npm.cmd run build
cargo fmt --check --manifest-path src-tauri/Cargo.toml
cargo check --locked --manifest-path src-tauri/Cargo.toml
npm.cmd run tauri -- build --no-bundle
```

A última linha gera um executável de produção. Distribua-o com o `spring.jar` ao lado e o Java/WebView2 disponíveis. O piloto tem empacotamento de instalador desativado.

## Dados e apresentação

- A partida vem do `tracking_sample.json` versionado do core, carregado pelo servidor por padrão. As consultas usam `GET /api/v1/analytics/players` e `GET /api/v1/analytics/player/{id}/stats` e `/heatmap`.
- A cor representa quatro faixas proporcionais ao tempo máximo numa célula para o jogador atual. A tabela mostra os segundos de cada célula com ocupação. A grade mantém linhas e colunas do servidor e as marcações representam o campo de 105 × 68 m.
- Para a análise no desktop, uma coluna curta mantém a seleção à vista ao lado das métricas e do campo. Abaixo de 730 px a seleção sobe para o topo. Abaixo de 450 px as métricas ocupam duas colunas. O ajuste ficou restrito a duas regras responsivas, sem alteração na API ou no componente React.
- O tema usa o fundo de estádio, o logo, o vermelho e o papel existentes, com Oswald para títulos e métricas e Inter Tight nos controles. O campo é a visualização principal. As transições de dados mostram estados de carregamento, vazio e erro, com tentativa manual e sem animação.

[Identidade visual](../docs/reference/identidade-visual.md) · [Validação local](evidence/README.md)

## Comparação com JavaFX

| Aspecto | JavaFX medido na TA-142 | Piloto |
| --- | --- | --- |
| Fluxo | Aplicativo com navegação, importação, análise e idiomas | Uma tela, em português, com a partida de exemplo |
| Ajuste de janela | Layout, controles e estilos JavaFX | Breakpoints CSS com os mesmos componentes |
| Spring local | Launcher empacotado inicia ou reaproveita servidor | Processo próprio e erro recuperável para porta ocupada |
| Instalação | Imagem de aplicativo com Java e Spring, 112 MiB | Build exige Rust/MSVC. Execução exige Java e WebView2 |
| Tempo e memória | Primeira janela em 1,16–2,81 s. API pronta em 5,37–7,42 s. Working set de 417–423 MiB | Medição comparável pendente em pacote equivalente |

A TA-142 mantém JavaFX como base de entrega. A tela piloto permite avaliar CSS responsivo e a integração nativa com Spring. Uma decisão de migração ainda depende de empacotamento equivalente, cobertura das telas, localização e validação em máquinas limpas.
