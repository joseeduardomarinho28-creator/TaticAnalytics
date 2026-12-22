# TA-131: precisão do `ground_flow` no clipe Argentina–Argélia de 60 s

## Critério de aceite (registrado antes de medir qualquer erro)

O critério foi escrito em 22/12/2026, antes de existir qualquer clique deste clipe, e versionado antes de gerar as calibrações. Ele usa as metas da TA-59 sem mudança.

1. **Erro por quadro:** em cada um dos 8 quadros de validação (151, 331, 471, 861, 1091, 1291, 1481 e 1691), mediana ≤ 1,0 m e máximo ≤ 2,0 m, contando todos os cliques salvos. A média geral não compensa um quadro reprovado.
2. **Nenhum quadro sem medida:** quadro de validação sem calibração conta como reprovado. Não se troca o quadro depois de ver o resultado.
3. **Distâncias conhecidas:** erro ≤ 5% nestes nove pares: 8–9, 9–6 e 27–35 no quadro 151; 8–9, 13–21 e 22–14 no 1091; 8–9, 27–35 e 36–28 no 1691. Par sem clique fica sem medida e não aprova.
4. **Cobertura:** ≥ 95% dos quadros calibrados e nenhuma lacuna acima de 0,5 s, com `max_continuity_metres` em 0,20 m.
5. **Vídeo revisado do início ao fim.** O `ground_flow` continua desligado por padrão.

## Configuração congelada antes da avaliação

- Quadros-chave: 1, 121, 181, 271, 401, 541, 751, 961, 1061, 1121, 1201, 1581 e 1789, com 8 cliques cada. O 1381 foi pulado na sessão de cliques.
- `ground_flow`: `configs/camera.ground_flow.json`, sem outra mudança. Comparação: configuração padrão (`orb_keyframe`).
- Área útil `0,60,1920,1140`, a mesma da TA-217. Lente estimada automaticamente em cada execução, sem valor imposto.
- **Consequência já esperada:** sem o 1381, o intervalo 1201–1581 tem 380 quadros. A propagação aceita no máximo 150 quadros a partir de cada lado, então os quadros 1352 a 1430 (79 quadros, 2,7 s) ficam sem calibração por regra. Isso reprova o item 4 antes de qualquer medição.
