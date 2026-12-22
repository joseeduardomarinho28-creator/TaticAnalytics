# TA-217: `ground_flow` no clipe Noruega–França

## Critério de aceite (registrado antes de medir qualquer erro)

Este critério foi escrito e versionado antes de rodar a deriva *leave-one-out* e antes de existir qualquer clique de validação. Ele usa as metas da TA-59 sem mudança.

**Quadros de validação**, escolhidos no meio de cada intervalo entre quadros-chave, onde a propagação está mais longe dos cliques de calibração:

| Quadro | Tempo (s) | Intervalo | Trecho | Pontos sugeridos (números do mapa) |
|---:|---:|---|---|---|
| 82 | 2,8 | 1–162 | bom | 2, 5, 6, 8, 9, 27, 28, 35, 36 |
| 403 | 13,8 | 322–483 | ruim | 2, 5, 6, 8, 9, 27, 28, 35, 36 |
| 563 | 19,3 | 483–643 | ruim | 2, 5, 6, 8, 9, 27, 28, 35, 36 |
| 884 | 30,4 | 804–964 | bom | 2, 5, 6, 8, 9, 27, 28, 35, 36 |
| 1205 | 41,4 | 1125–1285 | ruim | 5, 6, 8, 9, 13, 21 |
| 1687 | 58,0 | 1606–1767 | ruim | 1, 5, 8, 9, 13, 14, 18, 21, 22 |

**O `ground_flow` só é aceito neste clipe se todos os itens passarem:**

1. **Erro por quadro:** em cada um dos 6 quadros, mediana ≤ 1,0 m e máximo ≤ 2,0 m, contando todos os cliques. A estatística global não compensa um quadro reprovado.
2. **Nenhum quadro sem medida:** quadro de validação sem calibração conta como não aprovado. Não se troca o quadro depois de ver o resultado.
3. **Distâncias conhecidas:** erro ≤ 5% nestes nove pares: 8–9, 27–35 e 36–28 nos quadros 403 e 884; 8–9 e 9–6 no quadro 1205; 13–21 no quadro 1687.
4. **Cobertura:** ≥ 95% dos quadros calibrados e nenhuma lacuna acima de 0,5 s, com `max_continuity_metres` em 0,20 m. Se só este item falhar, a precisão pode ser aprovada, mas a cobertura fica registrada como pendente, e a decisão de usar é do José Eduardo.

A deriva *leave-one-out* é diagnóstico e não substitui os cliques independentes. Referência para leitura: mediana ≤ 1,0 m e máximo ≤ 2,0 m por quadro-chave.
