# TA-246: detectar e pular quadros repetidos

Medições de 25/12/2026. Os vídeos são locais e não estão no repositório. Uso: [guia](../guides/quadros-repetidos.md).

## Medida

As cópias passam por nova compressão e não são idênticas. A média do quadro inteiro não serve: poucos jogadores em movimento quase não a mudam. A medida é a **maior mudança média entre blocos de 16×16 px**, em tons de cinza, contra o quadro anterior.

Cópias geradas com o filtro `fps` do FFmpeg a partir de clipes sem repetição (gabarito conhecido), em H.264:

| Clipe gerado | Cópias: mediana / máximo | Quadros reais: mínimo / mediana |
|---|---:|---:|
| 23,976 → 30, 1080p, CRF 18 | 2,3 / 3,7 | 12,8 / 43,9 |
| 23,976 → 30, 1080p, CRF 28 | 8,0 / 11,4 | 13,1 / 42,0 |
| 23,976 → 30, 1080p, CRF 34 | 14,9 / 19,9 | 10,6 / 40,2 |
| 25 → 30, 1080p, CRF 28 | 2,5 / 9,6 | 53,5 / 108,8 |
| 25 → 30, 720p, CRF 28 | 1,8 / 11,2 | 37,5 / 91,4 |
| 23,976 → 30, 360p, CRF 30 | 11,2 / 15,9 | 3,7 / 17,8 |

Um limiar fixo de 3, como no teste A1, perde quase todas as cópias com CRF 28. Com CRF 34 e em 360p as faixas se cruzam, e nenhum limiar fixo serve.

## Regra

Um quadro é cópia quando:

1. a mudança é de no máximo **12**;
2. ela é de no máximo **0,3** do movimento do lado mais calmo, olhando 0,1 s antes e 0,1 s depois;
3. o trecho parado a que ele pertence dura no máximo **0,1 s** (3 quadros a 30 fps, 6 a 60 fps).

A regra 3 protege pausa e cena parada: um trecho parado mais longo fica inteiro. A regra 2 exige movimento dos **dois** lados, então o começo e o fim do clipe também ficam. Com menos de 2% de cópias, não é conversão de taxa e a execução não muda.

| Clipe gerado | Achadas com 0,3 | Reais removidos com 0,3 | Achadas com 0,4 | Reais removidos com 0,4 |
|---|---:|---:|---:|---:|
| 23,976 → 30, 1080p, CRF 18 | 100 de 100 | 0 | 100 | 0 |
| 23,976 → 30, 1080p, CRF 28 | 80 de 100 | 0 | 98 | 0 |
| 23,976 → 30, 1080p, CRF 34 | 7 de 100 | 0 | 17 | 1 |
| 23,976 → 60, 1080p, CRF 28 | 265 de 360 | 0 | 308 | 0 |
| 25 → 30, 1080p e 720p, CRF 28 | 83 de 83 | 0 | 83 | 0 |
| 23,976 → 30, 360p, CRF 30 | 4 de 100 | 1 | 16 | 8 |
| 23,976, sem conversão, CRF 28 | 0 de 0 | 0 | 0 | 0 |

Ficou 0,3, porque perder uma cópia deixa o resultado como hoje, e remover um quadro real perde informação. Os limites foram escolhidos nestes mesmos clipes, então a tabela não é um teste independente.

## Clipes locais

| Clipe | Cópias achadas | Efeito |
|---|---:|---|
| `teste_partida` (30 fps) | 249 de 1.248 | 999 quadros a 24,014 fps |
| Argentina × Áustria, gravação de tela curta | 28 de 139 | 111 quadros a 20,978 fps |
| Argentina × Argélia, gravação de tela | 4 de 1.789 | nenhum (menos de 2%) |
| Noruega × França, gravação de tela | 0 de 1.767 | nenhum |
| A1c, já sem cópias | 0 de 911 | nenhum |
| Sete clipes do SoccerNet GSR (25 fps) | 0 de 5.250 | nenhum |

No `teste_partida`, até o quadro 1140 são as mesmas 229 cópias do A1c, quadro a quadro. Depois dele, onde o player foi pausado, o A1 removia 53 quadros e esta regra remove 20: as paradas longas ficam. Só o `teste_partida` tem lista de cópias para conferir. Nos outros, ninguém olhou as cópias uma a uma.

**Custo:** de 10 a 18 ms por quadro em 1080p e 1200p, com a decodificação (3,5 ms em 720p), no notebook. O pipeline na T4 levou de 0,75 a 1,4 s por quadro na TA-133, então a detecção custa cerca de 1% a 2%. Ficam na memória dois quadros em cinza e um número por quadro.

## Por que renumerar com um mapa

O contrato fixa `timestamp = frame_id / frame_rate`, o validador mede a velocidade com essa taxa, o `java_core` só soma distância e posse entre `frame_id` seguidos, e os anéis exigem um quadro do `tracking.json` para cada quadro da calibração. Simulação com o rastreamento A1c salvo e as regras reais de exportação, até o quadro 1140:

| Saída | Descartes de jogador por velocidade | Lacunas | Distância (m) |
|---|---:|---:|---:|
| Hoje (30 fps) | 730 | 566 | 1.742 |
| Repetir a posição na cópia, tempo do contrato | 770 | 637 | 1.697 |
| Regras no tempo real, numeração original, sem o que o contrato proíbe | 538 | 622 | 1.702 |
| Só quadros mantidos, na taxa do conteúdo (24,014 fps) | 334 | 361 | 1.851 |

Só a última corrige o tempo sem mudar o contrato, por isso foi a escolhida. Ela depende do mapa para voltar ao quadro original.

## Quem assume taxa constante ou quadros seguidos

| Parte | O que assume | Com a opção ligada |
|---|---|---|
| Exportador e validador v1/v2 | `frame_id` contíguo e tempo pela taxa | atendido |
| `java_core` | quadros seguidos; usa o `timestamp` | atendido, sem mudança |
| Regras contadas em quadros (confirmação 3, trilha mínima 15) | taxa fixa | cobrem 25% mais tempo a 24 fps, como no A1c |
| Calibração e `camera_motion` | quadro original | rodam no vídeo inteiro; cada quadro mantido leva a sua matriz |
| Calibração publicada, `desktop-pilot` | mesmo número de quadros e mesma taxa | não é publicada; anéis desligados |
| JavaFX (`frontend`) | não usa número de quadro nem taxa no código principal | sem efeito |

## Exportação TrackNet

O TrackNet recebe quadros seguidos e aprende o movimento da bola. Uma cópia dá movimento zero e depois um salto, então **a exportação deveria pular as cópias**. Fica para outra tarefa: os nomes dos arquivos e os rótulos usam o número do quadro original, a cópia pode ter marcação própria, e é preciso decidir qual das duas marcações vale.

## Não verificado

- O pipeline completo com modelos e GPU não foi rodado com a opção. Os 334 descartes vêm do rastreamento A1c, com os mesmos quadros mantidos até o 1140.
- Nada foi comparado com gabarito de posições.
- Trocas de cena e vídeos com cópias só em parte do clipe não foram medidos.
