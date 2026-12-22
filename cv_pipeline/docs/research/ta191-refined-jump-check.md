# TA-191: Verificação de saltos por dois vizinhos, refinada

Refinamento da regra opt-in da TA-158 ([`ta158-two-neighbour-jump-check.md`](ta158-two-neighbour-jump-check.md)) para não criar degraus acima de 40 km/h. A regra continua **desligada por padrão**; só o José Eduardo habilita, depois de aprovar os números. Nenhuma mudança no formato do JSON nem no comportamento padrão, e nenhuma suavização no lado do produtor.

> **"Plausível" quer dizer só cinematicamente plausível.** Não há verdade de campo: um ponto plausível não é afirmado como corrida real.

## O que mudou

- Novo parâmetro `apply_export_rules(..., two_neighbour_continuity_check=False)`. Só vale junto com `two_neighbour_jump_check=True` (senão `ValueError`). Com os dois desligados nada muda; com só o da TA-158 ligado, o comportamento da TA-158 é idêntico.
- Depois da checagem por dois vizinhos, cada trilha sobrevivente é conferida inteira (`_break_stretches`):
  1. Marca como *ancorados* os pontos que uma passada "primeiro ponto como referência, depois último ponto mantido" (a ideia da TA-122) manteria **na trilha que sobrou da checagem da TA-158**. Essas âncoras são recalculadas ali: não são o conjunto exportado pela TA-122, porque a referência inicial (o primeiro ponto sobrevivente, sem a regra de início não confirmado) e o limite de jogadores por quadro (aplicado só depois, em ponto fixo) são diferentes.
  2. Os pontos ancorados nunca são omitidos por esta etapa. Qualquer outro ponto só sobrevive se for alcançável (<= 40 km/h, contando os quadros decorridos) a partir do ponto mantido imediatamente antes e do próximo ponto ancorado. Um trecho recuperado que exigiria um degrau é omitido por inteiro.
- Efeito medido: nenhum degrau novo acima de 40 km/h nos dois jogos. **Não** há garantia de que a regra mantenha tudo o que a TA-122 mantém: ela pode descartar um ponto que a TA-122 exporta (ver "Descartes" abaixo).
- Primeira tentativa, descartada: manter o trecho mais longo de cada lado de uma quebra. Recuperava lacunas, mas descartava 8.502 observações (`teste_partida`) e 2.127 (`noruega`) que a TA-122 mantém; por isso passou a ancorar em uma passada no estilo da TA-122 (com as ressalvas acima).

## Medição

Mesmo script ([`measure_two_neighbour.py`](../../scripts/measure_two_neighbour.py)), mesmas entradas e métricas da TA-158 (ver o método lá). Mudança no script: apenas foi acrescentada a variante `refined` ao JSON de saída; todas as chaves anteriores continuam e **reproduzem exatamente** a linha de base da TA-158 (conferido nos dois jogos). Comando:

```bash
python cv_pipeline/scripts/measure_two_neighbour.py ~/.taticanalytics/outputs/ta130/kaggle-run/agnostic/work/batches
python cv_pipeline/scripts/measure_two_neighbour.py ~/.taticanalytics/outputs/noruega/analise/base/work/batches
```

Dados e vídeos ficam só locais; abaixo há apenas números agregados.

### `teste_partida` (1.248 quadros)

| Métrica | TA-122 (padrão) | TA-158 (dois vizinhos) | TA-191 (refinada) |
|---|---:|---:|---:|
| `speed_jump` (jogador) | 730 | 118 | 728 |
| Observações de jogador exportadas | 24.065 | 24.678 | 24.068 |
| Recuperadas vs. TA-122 | — | 617 | 7 |
| Recuperadas plausíveis / degrau > 40 km/h | — | 268 / 349 | 7 / 0 |
| Descartadas vs. TA-122 | — | 4 | 4 |
| Lacunas de trajetória | 566 | 237 | 563 |
| Distância bruta (m) | 2.111,25 | 2.390,60 | 2.112,26 |
| Distância com média móvel de 0,2 s (m) | 1.745,67 | 1.973,58 | 1.746,47 |
| Velocidade máxima bruta (km/h) | 40,48 | 132,04 | 40,48 |
| Velocidade máxima com média móvel de 0,2 s (km/h) | 38,80 | 52,01 | 38,80 |
| Passos consecutivos > 40 km/h | 5 | 350 | 5 |

### `noruega` (1.767 quadros)

| Métrica | TA-122 (padrão) | TA-158 (dois vizinhos) | TA-191 (refinada) |
|---|---:|---:|---:|
| `speed_jump` (jogador) | 118 | 23 | 119 |
| Observações de jogador exportadas | 13.416 | 13.502 | 13.416 |
| Recuperadas vs. TA-122 | — | 97 | 4 |
| Recuperadas plausíveis / degrau > 40 km/h | — | 25 / 72 | 4 / 0 |
| Descartadas vs. TA-122 | — | 11 | 4 |
| Lacunas de trajetória | 898 | 824 | 894 |
| Distância bruta (m) | 1.201,05 | 1.248,81 | 1.201,41 |
| Distância com média móvel de 0,2 s (m) | 889,84 | 922,58 | 890,02 |
| Velocidade máxima bruta (km/h) | 40,60 | 81,90 | 40,60 |
| Velocidade máxima com média móvel de 0,2 s (km/h) | 39,53 | 61,12 | 39,53 |
| Passos consecutivos > 40 km/h | 2 | 74 | 2 |

## Leitura

- Critério "nenhum degrau novo acima de 40 km/h": **cumprido**. Os passos consecutivos > 40 km/h ficam exatamente iguais aos da TA-122 (5 e 2), e a velocidade máxima bruta não sobe (40,48 e 40,60 km/h). Essas métricas "brutas" usam as coordenadas em metros sem arredondar, como saem de `apply_export_rules`; as coordenadas do JSON exportado são arredondadas e podem dar valores ligeiramente diferentes.
- O custo é que quase todo o ganho da TA-158 some: a regra refinada recupera 7 posições em `teste_partida` (de 617) e 4 em `noruega` (de 97), e as lacunas caem só de 566 para 563 e de 898 para 894. A distância sobe 0,05% e 0,02%.
- Interpretação (hipótese, não verificada): quase todas as posições que a TA-158 recuperava estão em trechos deslocados que só se encaixam com um degrau na borda; sem o degrau, não há como aceitá-los sem verdade de campo. Não investiguei por que a maioria dos 268 e 25 pontos "plausíveis" da TA-158 também é rejeitada aqui.
- Descartes frente à TA-122 (4 em cada jogo), atribuídos conferindo os conjuntos de pontos: em `teste_partida`, os 4 são os mesmos da TA-158. Em `noruega`, 3 são também da TA-158 e **1 é novo desta regra**: o tracker 279 no quadro 916, exportado pela TA-122 e pela TA-158 e descartado como `speed_jump` pela TA-191. Ou seja, a regra pode descartar um ponto que a TA-122 mantém, porque as âncoras são recalculadas na trilha da TA-158 (referência inicial e limite de jogadores diferentes do padrão). Isso não é a promessa original; está registrado, não corrigido.
- Proposta (não implementada, muda semântica): derivar as âncoras da passada real da TA-122 (`_movement_pass`) em vez de recalculá-las, o que restauraria a garantia de nunca omitir um ponto da TA-122. Só escolher as âncoras na passada padrão seria insuficiente na ordem atual: uma futura garantia de preservação exigiria proteger essas âncoras também da pré-filtragem por dois vizinhos (que hoje pode omiti-las antes desta etapa) e do limite de jogadores por quadro (aplicado depois, em ponto fixo). Fica para decisão do José Eduardo junto com a habilitação. A verdade de campo (item 3) continua pendente; sem ela, tudo aqui segue sendo apenas cinematicamente plausível.
- Decisão pendente: o ganho da regra refinada é pequeno; cabe ao José Eduardo decidir se vale habilitar. Padrão mantido: desligada.

## Pendente (item 3 da TA-191)

A verdade de campo (conferir à mão uma amostra de trechos recuperados em vídeo, para separar corrida real de tremor) **continua pendente** e fora desta entrega. Sem ela, a conclusão segue sendo apenas "cinematicamente plausível".

## Não verificado

- Verdade de campo (acima).
- Só dois jogos locais; nenhum outro vídeo ou configuração de calibração.
- O efeito sobre `validate_output.py` não foi medido além das métricas de velocidade acima.
