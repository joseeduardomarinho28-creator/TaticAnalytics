# TA-155: onde a bola certa se perde

Medições de 29/12/2026 em dois clipes de 60 s, com a bola marcada à mão em todos os quadros: Noruega (1767) e Argentina (1789). Vídeos, marcações e detecções são locais e não estão no repositório. Como medir: [README](../../README.md#linha-de-base-da-bola-ta-155).

## Resumo

- **A maior perda é do detector.** Ele não propõe a bola certa em 34% dos quadros da Noruega e em 44% dos da Argentina.
- **Na Argentina, outros 17% se perdem depois da detecção** (311 quadros): em 185 um candidato errado mais confiante venceu, e em 126 a bola certa venceu, mas a regra de velocidade a retirou. Em 118 desses 126, a escolha do quadro anterior estava errada.
- **O pipeline aceita vários candidatos, mas escolhe um por quadro sem olhar os anteriores.** O problema é essa escolha, não a quantidade.
- **Uma provável bola reserva, parada 1 m fora da linha lateral, causa 203 das 505 escolhas erradas da Argentina.** As outras são quase todas junto aos pés de jogadores. Na Noruega, 295 das 305 são pontos fixos, vários deles marcas do campo.
- **Escolher usando os quadros anteriores e ignorar pontos fixos** levaria a cobertura de 39% para cerca de 51% na Argentina e de 59% para cerca de 63% na Noruega. É uma estimativa otimista: os parâmetros foram ajustados nos mesmos dois clipes.

## Medição completa

Detector atual (`football-ball-detection-v2.pt`, limiar 0,4, recortes de 640 px com sobreposição de 64) e calibração por câmera fixa. Um acerto fica a até 20 px da marca. A cobertura usa todos os quadros; a precisão, só aqueles em que a etapa deu uma bola.

| Etapa | Noruega: cobertura | precisão | Argentina: cobertura | precisão |
|---|---:|---:|---:|---:|
| Teto: há algum candidato certo | 66,3% | 66,4% | 56,4% | 57,3% |
| Mais confiante, sem filtro | 27,3% | 27,3% | 26,6% | 27,0% |
| Escolha depois da área útil e do campo | 62,5% | 78,4% | 46,1% | 62,0% |
| Exportada | 59,4% | 81,6% | 39,0% | 69,3% |

A 5 px os valores mudam no máximo 0,4 ponto: ou o ponto é quase exato, ou é outro objeto. A caixa da bola certa tem cerca de 9 a 10 px (mediana do lado maior).

Por visibilidade, câmera fixa, a 20 px:

| Clipe | Classe | Quadros | Teto | Exportada |
|---|---|---:|---:|---:|
| Noruega | visível | 1616 | 71,2% | 64,2% |
| Noruega | borrada | 60 | 35,0% | 18,3% |
| Noruega | oculta | 91 | 0% | 0% |
| Argentina | visível | 1486 | 66,8% | 46,6% |
| Argentina | borrada | 157 | 10,8% | 3,8% |
| Argentina | oculta | 146 | 0% | 0% |

Com a calibração padrão (`atual`), a exportada tem 22,2% de cobertura e 85,4% de precisão na Noruega, onde só 618 quadros têm calibração, e 42,6% e 78,3% na Argentina.

## 1. Que etapa retirou a bola certa

Câmera fixa. Cada quadro entra em uma só linha.

| Destino | Noruega | Argentina |
|---|---:|---:|
| Exportada certa | 1049 (59,4%) | 698 (39,0%) |
| O detector não propôs a bola certa | 595 (33,7%) | 780 (43,6%) |
| **Perdida depois da detecção** | **123 (7,0%)** | **311 (17,4%)** |
| – área útil | 0 | 0 |
| – filtro do campo | 18 | 0 |
| – um candidato errado mais confiante venceu | 50 | 185 |
| – venceu, mas `speed_jump` a retirou | 55 | 126 |
| – outra regra de exportação | 0 | 0 |

- **Área útil:** zero é esperado, porque o detector já recebe a imagem mascarada.
- **Filtro do campo:** nos 18 quadros da Noruega, a bola foi projetada de 1,0 a 3,4 m além da linha lateral mais distante. Pode ser bola no alto; não conferi.
- **`speed_jump`:** a regra compara com a bola escolhida no quadro anterior, mesmo que ela estivesse errada ou já tivesse sido retirada. Assim, a volta do objeto errado para a bola certa parece um salto. A escolha anterior estava errada em 118 dos 126 casos da Argentina e em 44 dos 55 da Noruega. A regra também retira bolas erradas: 196 e 68.
- **Quando a saída está errada, quase sempre faltava o candidato certo:** 239 das 309 bolas erradas exportadas na Argentina e 201 das 237 na Noruega. Falta ao pipeline a opção de dizer "sem bola".
- **Na calibração padrão da Argentina** a perda depois da detecção cai para 246 quadros: 107 para um rival, 99 para `speed_jump` e 40 sem calibração.

## 2. É por causa de mais de uma bola?

**Em parte.** O pipeline recebe todos os candidatos, aplica os filtros a cada um e exporta no máximo uma bola, a mais confiante. Mais de um candidato não o quebra, mas ele não tem memória para saber qual deles é a bola do jogo.

| Candidatos por quadro | Noruega | Argentina |
|---|---:|---:|
| Média, antes dos filtros | 4,9 | 2,1 |
| Média, dentro do campo | 1,1 | 1,2 |
| Quadros com dois ou mais dentro do campo | 28% | 34% |
| Quadros com o certo e pelo menos um rival | 463 | 535 |
| – desses, o rival venceu | 50 (11%) | 185 (35%) |

A confiança separa mal os dois na Argentina: mediana de 0,78 nos certos e 0,65 nos errados (0,84 e 0,53 na Noruega).

### Quem vence no lugar da bola

Agrupei as escolhas erradas pela posição no campo. Um ponto fixo no campo enquanto a câmera se move é um objeto parado.

| Clipe | Posição (m) | Escolhas erradas | O que parece |
|---|---|---:|---|
| Argentina | (28,6; 69,0) | 203 | objeto branco e redondo no chão, fora da linha: **provável bola reserva** |
| Argentina | (−0,3; 10,1) | 12 | marca a cerca de 10 m do canto |
| Argentina | espalhadas | 290 | pés de jogadores (amostra abaixo) |
| Noruega | (85,8; 58,0) | 96 | ponto branco no gramado, sem identificação |
| Noruega | (95,0; −0,2) e (10,1; −0,2) | 126 | marcas a cerca de 10 m do canto |
| Noruega | (47,0; 34,4) | 32 | ponto branco no gramado, sem identificação |
| Noruega | (11,1; 34,0) e (93,9; 34,0) | 38 | marcas do pênalti |
| Noruega | outras | 13 | 3 em outro ponto fixo |

**O que é observação e o que é hipótese.** Que os pontos são parados vem dos números: variam poucos centímetros durante vários segundos. A identificação é minha, em recortes de quadros isolados. A posição das marcas do pênalti e do canto combina com as medidas oficiais. "Bola reserva" é hipótese: tem a forma e o tamanho de uma bola, mas não há como confirmar.

- **Parados, no total:** 295 de 305 na Noruega (97%) e 215 de 505 na Argentina (43%).
- **A provável bola reserva** venceu a bola certa em 89 dos 185 quadros. Também era a escolha anterior em 52 dos 118 `speed_jump` causados por escolha errada. Somando, ela explica 141 dos 311 quadros perdidos (45%).
- **Ela está exatamente no limite do filtro**, que aceita até 1 m fora da linha. Foi detectada em 1210 quadros e aceita em 317, por diferenças de centímetros. Na calibração padrão ela cai em 69,1 a 69,3 m e nunca é aceita, o que ajuda a explicar por que essa calibração exporta mais bolas certas neste clipe.
- **Os 290 espalhados:** em uma amostra de 30, uniforme no tempo, todos estavam ao lado de um jogador, e a maioria tinha forma de chuteira. Alguns são redondos e não dá para distinguir. Nos 30, a marca manual estava em outro lugar, a mais de 100 px.

### Quanto a escolha com memória recuperaria

Simulação sobre os candidatos salvos, sem rodar o modelo, seguida da regra de velocidade. Sem mudanças, ela reproduz as quatro exportações reais sem nenhuma diferença. O limite com estes candidatos e filtros é de 1154 quadros na Noruega e 1009 na Argentina.

> **Ajustado nos mesmos dois clipes.** Regras e parâmetros foram escolhidos vendo estes resultados. Servem para decidir o que testar, não como ganho esperado em outros jogos.

| Escolha | Noruega: certas | cobertura / precisão | Argentina: certas | cobertura / precisão |
|---|---:|---:|---:|---:|
| Atual | 1049 | 59,4 / 81,6% | 698 | 39,0 / 69,3% |
| Filtro de parados que já existe (TA-141, 6 s) | 1049 | 59,4 / 97,3% | 698 | 39,0 / 73,9% |
| Ignorar pontos fixos antes de escolher | 1115 | 63,1 / 95,9% | 810 | 45,3 / 79,7% |
| Trajetória, só quadros anteriores | 1117 | 63,2 / 90,7% | 865 | 48,4 / 78,9% |
| **Pontos fixos + trajetória, só anteriores** | **1118** | **63,3 / 99,4%** | **921** | **51,5 / 87,9%** |
| Pontos fixos + trajetória, clipe inteiro (Viterbi) | 1111 | 62,9 / 99,6% | 943 | 52,7 / 94,2% |

- **A melhor opção com quadros anteriores** recupera 223 quadros na Argentina, em saldo (perde 37 que hoje saem certos), e 69 na Noruega (perde 19).
- **O ganho não é uniforme.** Nos dois últimos décimos do clipe da Argentina, essa opção acerta menos que hoje: 47 quadros contra 72.
- **Seguir só a última bola piora a Argentina.** A versão simples, que aceita apenas o que está ao alcance da última escolha, ficou entre 24% e 37%: ela se prende ao objeto errado. É preciso comparar trajetórias.
- **O filtro da TA-141 age depois da escolha.** Ele retira a bola errada, mas não devolve a certa.
- **Margem do campo:** reduzir de 1 m para 0,9 m bastaria para subir a Argentina a 45,1%, sem mudar a Noruega. Isso só tira este objeto do limite; em outro jogo ele pode estar 20 cm mais perto.

<details>
<summary>Regras simuladas</summary>

- **Ponto fixo:** o candidato é ignorado se já houve candidatos a menos de 0,5 m dele em pelo menos 3 intervalos de 1 s anteriores. Não há proteção para bola parada em falta, escanteio ou pênalti.
- **Trajetória:** cada caminho soma `confiança − 0,45` por candidato, com passos de até 100 km/h e lacunas de até 30 quadros. Trocar de caminho custa 2. O quadro fica sem bola se o melhor candidato estiver mais de 1 ponto abaixo do melhor caminho.
- **Variação:** nas 12 combinações testadas de pontos fixos com trajetória só de quadros anteriores, a cobertura ficou entre 60,1% e 63,9% na Noruega e entre 48,0% e 51,5% na Argentina. A precisão ficou entre 96,4% e 99,8% e entre 81,7% e 96,2%.
- **TA-141:** reproduzida com os jogadores já exportados, não com todos os detectados.

</details>

## 3. Como subir o teto

A escolha não passa do teto. Dos quadros sem candidato certo, **465 de 595 na Noruega e 494 de 780 na Argentina têm a bola marcada como visível**. Os demais são ocultos (91 e 146) ou borrados (39 e 140).

O que as pesquisas já propõem; nada disto foi rodado aqui:

| Proposta | Onde está | Alvo |
|---|---|---|
| Comparar a grade atual com outra grade de recortes e com o quadro inteiro em resolução maior | [TA-144](literature-ball-detection.md#prioritized-candidates), item 3 | bola visível; não exige treino |
| RF-DETR ajustado, nos mesmos recortes | [TA-219](ta219-transformers.md), seção 2.2 | bola visível; exige ajuste e conferir a licença dos dados |
| Mapa de confiança no estilo FootAndBall | TA-144, item 3 | bola pequena; termos dos pesos não confirmados |
| Modelo de vários quadros: WASB-SBDT, que tem resultado em futebol, ou TOTNet e TrackNetV4, avaliados em esportes de raquete | TA-144, item 4; TA-219, seção 2.2 | bola borrada; termos dos pesos não confirmados |
| Posição provável pelos jogadores próximos | TA-144, item 5 | bola oculta; seria estimativa, não detecção |

As duas pesquisas avisam que um detector novo não resolve sozinho a escolha entre candidatos. Os números acima confirmam isso para a Argentina.

**Não medido:** candidatos abaixo do limiar 0,4 não foram salvos. Não dá para saber quantas bolas visíveis o modelo atual acharia com um limiar menor. Isso pede só uma nova passada do `detect`, sem treino.

## Próximos passos sugeridos

1. Testar a escolha por trajetória com pontos fixos em **clipes marcados que não foram usados aqui**, incluindo bola parada em falta e escanteio.
2. Repetir o `detect` com limiar menor e medir o teto de novo.
3. Só depois comparar grades de recortes e modelos novos.

## Limites

- São dois clipes, e quadros vizinhos são parecidos. Não calculei margem de erro.
- Há uma só marcação por clipe. O ponto da bola oculta é estimado, e a revisão da Argentina apontou 50 quadros com classe duvidosa.
- As detecções e as exportações são de execuções separadas em GPU, mas a repetição das regras sobre as detecções deu as mesmas posições.
- Os scripts desta análise não foram incluídos no repositório. O `measure_ball_detector.py` reproduz só a seção "Medição completa".
