# TA-131: precisão do `ground_flow` no clipe Argentina–Argélia de 60 s

**Resultado: o `ground_flow` está reprovado neste clipe.** Ele calibrou 947 de 1.789 quadros (52,9%). Dos 8 quadros de validação, 6 ficaram sem calibração e os outros 2 passaram dos limites (mediana de 1,51 m e 1,84 m, máximo de 2,80 m e 3,82 m).

**A propagação padrão (`orb_keyframe`) foi muito melhor, mas também não atende ao critério completo.** Com os mesmos 13 quadros-chave, ela calibrou 1.710 quadros (95,6%). Nos 6 quadros de validação que calibrou, a maior mediana é 0,18 m e o maior erro é 0,46 m, e as nove distâncias passam. Faltam os quadros 331 e 861, sem calibração, e há uma lacuna de 0,69 s (limite de 0,5 s).

Nada muda no código nem nos padrões, e nada foi ajustado depois de ver os erros. Este é um clipe diferente do da issue: os quadros 31, 211 e 841 são de uma gravação de 30 s (1920×1080, 900 quadros) cujo vídeo e cliques não estão nesta máquina. **Os números da TA-59 não foram reproduzidos nem corrigidos.**

## Critério de aceite (registrado antes de medir qualquer erro)

O critério usa as metas da TA-59 sem mudança. **O primeiro registro versionado é posterior aos cliques e anterior às calibrações.** A ordem em 22/12/2026 (UTC−3) foi:

| Hora | Evento | Evidência |
|---|---|---|
| 14:15:01 | Guia de cliques salvo, já com os cinco itens do critério | data de modificação do arquivo local; SHA-256 `a2540d9d89cf842c85fd95b364734e837b44050e4c1784787ffe3b2cc7afa9b1` |
| 14:19:46 a 14:43:13 | Cliques de ajuste salvos | datas dos arquivos locais |
| 14:58:02 | Último salvamento dos cliques de validação | data do arquivo local |
| 14:58:54 | Critério e configuração versionados | commit `7b04236` |
| 15:01:17 e 15:26:46 | Calibrações `ground_flow` e padrão salvas | datas dos arquivos locais |

O guia indica que o critério é anterior aos cliques, mas a data de um arquivo local pode ser alterada e não equivale a um registro versionado. O que o Git registra é a versão do critério às 14:58:54, antes de existir calibração ou erro medido.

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

> **Correção depois da medição:** a previsão acima vale só para o `ground_flow`. O limite de 150 quadros se aplica a quadros com uma única fonte. O método padrão compara cada quadro direto com os dois quadros-chave e calibrou os 379 quadros do intervalo 1201–1581.

## Dados e método

- Vídeo de 60 s do mesmo jogo da TA-59, em outra gravação: 1.789 quadros, 29,11 fps, 1920×1200.
- Ajuste: 13 quadros e 104 cliques. Validação: 8 quadros e 78 cliques, em quadros que não são quadros-chave. Todos os pontos de validação pedidos foram salvos.
- Em três quadros-chave, um ponto salvo difere do sugerido: 751 (12 no lugar do 19), 1121 (13 no lugar do 14) e 1201 (36 no lugar do 13). O 1121 tem o maior erro de ajuste, 1,12 m em um ponto, dentro do limite de 1,25 m da ferramenta. Os outros ficam em até 0,46 m. Nenhum clique foi refeito.
- As duas execuções usaram o mesmo `k1 = -0,03`, estimado pelo próprio `camera_motion` a partir dos quadros-chave. Na Noruega (TA-217) a estimativa foi inconclusiva e ficou em zero.
- Só o `camera_motion` rodou. Os hashes das pastas de ajuste e de validação são iguais antes e depois.

```sh
python src/camera_motion.py --video <clipe.mp4> --calibration <quadros-chave> \
  [--config configs/camera.ground_flow.json] --roi 0,60,1920,1140 --no-video --output <pasta>
python src/validate_calibration.py evaluate --camera-calibration <pasta>/camera_calibration.json \
  --validation <cliques> --video <clipe.mp4> --json-output <relatorio.json>
```

## Erro nos quadros de validação

Erros em metros, mediana / máximo:

| Quadro | Cliques | `ground_flow` | Padrão (`orb_keyframe`) |
|---:|---:|---:|---:|
| 151 | 7 | sem calibração | 0,13 / 0,37 |
| 331 | 10 | sem calibração | **sem calibração** |
| 471 | 10 | sem calibração | 0,18 / 0,31 |
| 861 | 10 | sem calibração | **sem calibração** |
| 1091 | 9 | sem calibração | 0,13 / 0,46 |
| 1291 | 11 | sem calibração | 0,13 / 0,39 |
| 1481 | 10 | **1,51 / 2,80** | 0,14 / 0,27 |
| 1691 | 11 | **1,84 / 3,82** | 0,15 / 0,34 |

Erro relativo nas nove distâncias:

| Quadro | Par | `ground_flow` | Padrão |
|---:|---|---:|---:|
| 151 | 8–9 | sem medida | 0,07% |
| 151 | 9–6 | sem medida | 0,81% |
| 151 | 27–35 | sem medida | 1,05% |
| 1091 | 8–9 | sem medida | 0,22% |
| 1091 | 13–21 | sem medida | 0,04% |
| 1091 | 22–14 | sem medida | 2,52% |
| 1691 | 8–9 | 3,24% | 0,13% |
| 1691 | 27–35 | **6,87%** | 0,52% |
| 1691 | 36–28 | **6,85%** | 3,32% |

| Item do critério | `ground_flow` | Padrão |
|---|---|---|
| 1. Erro por quadro | **reprovado** (0 de 8 passam) | 6 de 8 passam; os outros 2 não têm medida |
| 2. Nenhum quadro sem medida | **não atendido** (faltam 6) | **não atendido** (331 e 861) |
| 3. Nove distâncias ≤ 5% | **não atendido** (1 passa, 2 falham, 6 sem medida) | atendido (até 3,32%) |
| 4. Cobertura ≥ 95% e lacuna ≤ 0,5 s | **não atendido** (52,9% e 6,63 s) | **não atendido** pela lacuna (95,6% e 0,69 s) |
| 5. Vídeo revisado | não feito | **pendente** |
| **Resultado** | **reprovado** | **não aprovado: boa precisão onde calibra, falhas de cobertura** |

## Cobertura

| Intervalo entre quadros-chave | `ground_flow` | Padrão |
|---|---:|---:|
| 1–121 | 117/119 | 117/119 |
| 121–181 | 23/59 | 59/59 |
| 181–271 | 2/89 | 89/89 |
| 271–401 | 62/129 | 127/129 |
| 401–541 | 31/139 | 125/139 |
| 541–751 | 118/209 | 167/209 |
| 751–961 | 168/209 | 191/209 |
| 961–1061 | 14/99 | 98/99 |
| 1061–1121 | 15/59 | 59/59 |
| 1121–1201 | 27/79 | 79/79 |
| 1201–1581 | 186/379 | 379/379 |
| 1581–1789 | 171/207 | 207/207 |

- **`ground_flow`:** dos 842 quadros sem calibração, 749 têm o fluxo perdido, 91 têm quadros-chave que discordam e 2 não têm verificação temporal.
- **Padrão:** dos 79 quadros sem calibração, 64 falham na verificação temporal de 0,20 m e 15 têm quadros-chave que discordam nas bordas. A maior lacuna é 642–661. O 331 foi rejeitado pelo salto de 0,302 m entre 331 e 332. O 861 está na lacuna 856–864, e o motivo registrado para ele é o salto de 0,289 m **entre 856 e 857**; o passo do próprio 861 foi de 0,027 m. O limite não foi afrouxado.

## Por que o `ground_flow` falha aqui

**1. O movimento entre quadros é medido com mais ruído do que na Noruega.** A tabela compara os passos de um quadro para o seguinte:

| Medida | Argentina–Argélia | Noruega (TA-217) |
|---|---:|---:|
| Passos perdidos | 204 de 1.788 (11,4%) | 38 de 1.766 (2,2%) |
| Pontos rastreados por passo (mediana, homografia) | 128 | 101 |
| Erro nos pontos separados (mediana, homografia) | 0,50 px | 0,18 px |

Não faltam pontos no gramado: há mais do que na Noruega. Todos os 204 passos perdidos falham na conferência com os pontos separados do ajuste. Desses passos, 79 estão entre os quadros 101 e 300 e 91 entre 901 e 1100, faixas que incluem viradas de câmera. É uma coincidência observada em blocos de 100 quadros: a relação entre velocidade da câmera e passo perdido não foi testada, e as faixas também têm trechos lentos. A origem do ruído (compressão da gravação, borrão ou outra) não foi isolada.

**2. A hipótese principal é o acúmulo de erro de um passo para o seguinte.** Os dados a apoiam, mas não a provam: a contribuição de cada passo não foi isolada. Cada passo perdido corta a ligação entre quadros-chave. Nenhum quadro calibrado pelo `ground_flow` teve confirmação dos dois lados: fora os quadros-chave, todos dependem de uma só fonte. No único intervalo longo sem passo perdido que recebeu os dois lados (601–691), eles discordam no gramado por mais de 2 m e os 91 quadros foram rejeitados.

Os dois métodos calibram 926 quadros em comum, ou 913 sem os 13 quadros-chave. Nesses 913, a diferença **entre os métodos** cresce com a distância até o quadro-chave:

| Distância (quadros) | Quadros | Diferença mediana (m) |
|---:|---:|---:|
| até 24 | 366 | 0,13 |
| 25–49 | 213 | 0,41 |
| 50–74 | 151 | 0,76 |
| 75–99 | 81 | 1,22 |
| 100–124 | 50 | 2,05 |
| 125–150 | 52 | 2,46 |

Esta tabela não mede erro contra a posição real. Ela compara as duas calibrações em uma grade fixa de pontos da imagem, projetada em metros, usando só os pontos que o método padrão coloca dentro do campo. O valor é a mediana da grade em cada quadro e depois a mediana entre os quadros. A validação por cliques é outra medida, feita em pontos conhecidos do campo.

O método padrão não acumula passos, porque compara cada quadro direto com o quadro-chave. Nos dois quadros em que há cliques e os dois métodos calibram, os cliques apoiam a leitura de que o desvio é do `ground_flow`: no 1481 (a 100 quadros do 1581) e no 1691 (a 110), o padrão erra até 0,34 m e o `ground_flow`, até 3,82 m.

**3. A verificação de 0,20 m não detectou o erro nesses dois quadros.** Ela compara quadros vizinhos. No 1481 e no 1691 o passo medido é de 0,04 m e 0,03 m, mas a mediana do erro nos cliques passa de 1,5 m. Continuidade baixa não prova precisão.

O 1381 pulado não explica o resultado geral. Ele aumenta a lacuna do trecho 1201–1581 e, clicado, poderia dar uma fonte ao 1291 e outra ao 1481. Os outros cinco quadros sem calibração e o 1691 não dependem dele.

## O que isso diz para as outras tarefas

- **TA-59:** a deriva acumulada é uma hipótese a testar para os quadros 31, 211 e 841. Não dá para confirmá-la sem os dados originais.
- **TA-217 (Noruega):** a mesma causa não explica bem os 3,20 m do 1687. Lá o ruído por passo é menor e a deriva medida em 160 quadros foi de até 0,26 m na mediana. A lente continua sendo a hipótese principal naquele clipe. O que vale para os dois é que quadros com uma só fonte não têm conferência.
- **TA-221:** os 8 quadros de validação também são dela. **Este relatório publica os erros deles**, mas de outros métodos. O método da TA-221 precisa estar congelado antes de abrir os próprios erros nestes quadros. Nenhum resultado da TA-221 foi consultado aqui.

## Recomendação

1. **Não adotar o `ground_flow` neste clipe.** Ele continua opcional e desligado por padrão.
2. **Se este clipe for usado agora, preferir a propagação padrão**, ciente de que 79 quadros ficam sem calibração, sem preenchimento. Aceitar a lacuna de 0,69 s é decisão do responsável pelo projeto.
3. **Não gastar mais cliques com o `ground_flow` antes de testar a hipótese do acúmulo.** Uma correção candidata é usar a comparação direta com o quadro-chave, como faz o método padrão, para limitar o desvio nos trechos com uma só fonte. Ela não foi implementada nem testada.
4. **Qualquer método ajustado depois deste relatório precisa de quadros de validação novos.** Estes 8 já foram vistos e servem só como regressão.

## Não verificado

- Os números originais da TA-59 e os quadros 31, 211 e 841.
- A revisão do vídeo do início ao fim. Nenhum vídeo de conferência foi gerado.
- O erro da propagação padrão no 331, no 861 e nas outras lacunas.
- O efeito do 1381 se ele for clicado, e a causa do ruído por passo.
- O efeito em métricas, bola e IDs: o pipeline completo não rodou.
