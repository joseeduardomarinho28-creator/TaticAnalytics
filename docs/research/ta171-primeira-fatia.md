# TA-171 · Primeira fatia no desktop Tauri

O piloto abre a análise de um jogador da partida de exemplo versionada no core. A navegação alterna entre perfil e ranking. O ranking usa a distância por padrão, permite ordenar pela velocidade máxima e oferece acesso ao perfil de cada jogador. A escolha de idioma (Português ou English) é salva localmente. O mapa mostra a grade devolvida pelo Spring. A tabela adjacente lista as zonas mais ocupadas e oferece acesso ao restante.

A [validação local e as capturas](../../desktop-pilot/evidence/ta171.md) usam o mesmo JAR e a mesma partida do piloto. Execute `npm.cmd test` e `npm.cmd run build` em `desktop-pilot`. Para iniciar a API e a janela, siga o [guia do piloto](../../desktop-pilot/README.md).

## Segunda fatia

A análise da partida de exemplo abre com posse por time e por jogador. Os percentuais usam a posse atribuída pelo Spring sem arredondamento prévio e os dois painéis exibem os tempos com uma casa decimal. A tela oferece acesso ao ranking e aos perfis dos jogadores. Consulte as [capturas da análise](../../desktop-pilot/evidence/ta171.md).

## Terceira fatia

O Tauri envia o JSON de rastreamento ao Spring, com limite inclusivo de 640 MiB, progresso, cancelamento e mensagens de validação. A análise da partida, o ranking e os perfis usam o identificador devolvido pelo servidor. Falhas preservam a partida ativa. Consulte a [evidência da importação](../../desktop-pilot/evidence/ta171.md).

## Quarta fatia

A análise exibe tempo de bola em jogo, total de posse atribuído aos dois times e atualização dos painéis. Aplicar um raio, inclusive com Enter no campo, consulta as posses por time e por jogador da partida ativa. O campo vazio deixa o Spring usar 2 m. O campo aceita vírgula ou ponto e exige um valor entre 0 e 50 m, com limites exclusivos.

O perfil mostra o tempo com a bola usando a posse por jogador com raio padrão, assim como no JavaFX. Após importar, o usuário pode voltar à partida de exemplo a partir da análise, do perfil ou do ranking.

## O que falta na TA-171

- Trazer ao perfil o resumo compacto de posse e o cartão de posição no ranking. Revisar os detalhes de navegação da tela inicial e do perfil, incluindo foco no seletor de jogador e busca na lista.
- Completar a biblioteca, a seleção de pasta e os metadados de partidas (TA-179) quando houver suporte de armazenamento e consulta.
- Integrar a associação de vídeo (TA-180), reprodução e controles sincronizados quando o fluxo de vídeo estiver disponível.
- Validar o empacotamento e a instalação em máquinas Windows limpas (TA-172). A animação está na TA-185.
