# Validação local · Windows

## Interface

As capturas [larga](wide.png) e [estreita](narrow.png) foram feitas no navegador Orca com o renderer de desenvolvimento consultando o Spring local. A janela nativa WebView2 também exibiu a análise do jogador 1, confirmada pela árvore do Windows UI Automation.

| Verificação | Observação |
| --- | --- |
| API ao vivo | O seletor apresentou 8 jogadores. Jogador 1 apresentou 2,90 m, 10,52 km/h e máximo de 0,43 s por zona. Jogador 2 apresentou 2,21 m, 10,07 km/h e máximo de 0,70 s. |
| Janela estreita | Em viewport configurado para 390 px, seleção e análise apareceram empilhadas. Medição com barra de rolagem vertical deu 375 px para a largura do documento e 375 px para a largura rolável. |
| Teclado | Tab alcançou o seletor. Seta para baixo selecionou o jogador 2. Tab e Enter abriram a tabela de zonas, com duas linhas ocupadas para esse jogador. |
| Contraste | Razões calculadas em sRGB para as cores sólidas. Papel sobre painel 14,55:1. Texto secundário sobre painel 9,47:1. Texto escuro sobre papel 16,47:1. Contorno de foco sobre painel 11,36:1. |
| Carregamento e vazio | Um proxy descartável devolveu `[]` após 1,5 s no endpoint de jogadores. A tela anunciou carregamento e depois “Nenhum jogador encontrado nesta partida.” |
| Erro | A janela nativa exibiu a porta ocupada e o controle “Tentar novamente”. |

A captura estreita mostra a área rolada para incluir o campo inteiro e a tabela. A verificação do teclado foi no navegador Orca. Leitor de tela, avaliação visual do anel em WebView2 e teste de zoom permanecem em aberto.

## Lifecycle nativo

1. Com a porta 18780 livre, o Tauri iniciou o Spring (PID 39972) e exibiu a análise da partida. Depois do fechamento da janela, a porta ficou livre e o Java saiu.
2. Um listener externo em 127.0.0.1:18780 (PID 35008) permaneceu ativo durante a abertura do Tauri (PID 38932). A janela mostrou “Porta 18780 indisponível” com erro Winsock 10048. O Tauri não abriu outro Java.
3. O listener de teste foi encerrado. O botão de nova tentativa iniciou o Spring (PID 39632), exibiu os oito jogadores e devolveu HTTP 200 na consulta de métricas do jogador 1.
4. O fechamento da janela do Tauri foi exercitado via `CloseMainWindow()`. A espera pelo PID 39632 terminou, e a inspeção de processos e sockets confirmou Java ausente e porta 18780 sem listener.

Para repetir o conflito, mantenha `node -e "require('node:net').createServer().listen(18780,'127.0.0.1')"` em um terminal e abra o Tauri em outro. Interrompa o Node e tente novamente pela janela.

## Checks

- `mvn.cmd -B -f java_core/pom.xml package` passou com 314 testes, zero falhas, erros ou skips.
- `npm.cmd run build` passou com typecheck e bundle Vite.
- `cargo check` e `cargo fmt --check` passaram. `npm.cmd run tauri -- dev` compilou e abriu a janela nativa.
- A validação nativa usou o build de desenvolvimento. Instalador, build Tauri de produção, desempenho comparável com JavaFX e ambiente Windows limpo ficaram fora da medição.
