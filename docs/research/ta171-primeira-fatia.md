# TA-171 · Primeira fatia no desktop Tauri

O piloto abre a análise de um jogador da partida de exemplo versionada no core. A navegação alterna entre perfil e ranking. O ranking usa a distância por padrão, permite ordenar pela velocidade máxima e oferece acesso ao perfil de cada jogador. A escolha de idioma (Português ou English) é salva localmente. O mapa mostra a grade devolvida pelo Spring. A tabela adjacente lista as zonas mais ocupadas e oferece acesso ao restante.

A [validação local e as capturas](../../desktop-pilot/evidence/ta171.md) usam o mesmo JAR e a mesma partida do piloto. Execute `npm.cmd test` e `npm.cmd run build` em `desktop-pilot`. Para iniciar a API e a janela, siga o [guia do piloto](../../desktop-pilot/README.md).

## O que falta na TA-171

- Levar a importação de JSON existente no Spring ao frontend Tauri e fazer as consultas usarem o ID da partida importada.
- Migrar a análise geral de partida e as visualizações de equipe, bola em jogo e posse já expostas pelo Spring.
- Completar a biblioteca, a seleção de pasta e os metadados de partidas quando houver suporte de armazenamento e consulta.
- Integrar mídia local, reprodução e controles sincronizados quando o fluxo de vídeo estiver disponível.
- Validar a paridade dos demais fluxos JavaFX, o empacotamento e a instalação em máquinas Windows limpas. A animação está na TA-185.
