# TA-246: detectar e pular quadros repetidos

Medições de 25/12/2026. Os vídeos são locais e não estão no repositório. Uso: [guia](../guides/quadros-repetidos.md).

## Medida

As cópias passam por nova compressão e não são idênticas. A média do quadro inteiro não serve: poucos jogadores em movimento quase não a mudam. A medida é a **maior mudança média entre blocos de 16×16 px**, em qualquer canal de cor, contra o quadro anterior. Em tons de cinza, um jogador com o mesmo brilho do fundo parecia parado: no teste sintético a mudança sobe de 1,8 para mais de 60 com a cor.

Cópias geradas com o filtro `fps` do FFmpeg a partir de clipes sem repetição (gabarito conhecido), em H.264:

| Clipe gerado | Cópias: mediana / máximo | Quadros reais: mínimo / mediana |
|---|---:|---:|
| 23,976 → 30, 1080p, CRF 18 | 3,0 / 4,3 | 15,7 / 47,0 |
| 23,976 → 30, 1080p, CRF 28 | 8,4 / 13,6 | 13,5 / 45,4 |
| 23,976 → 30, 1080p, CRF 34 | 15,2 / 22,7 | 13,0 / 43,2 |
| 23,976 → 60, 1080p, CRF 28 | 9,2 / 76,5 | 13,1 / 41,3 |
| 25 → 30, 1080p, CRF 28 | 5,8 / 11,4 | 63,0 / 143,8 |
| 25 → 30, 720p, CRF 28 | 7,2 / 12,7 | 51,5 / 117,0 |
| 23,976 → 30, 360p, CRF 30 | 11,3 / 16,0 | 3,8 / 18,0 |

As faixas se cruzam em vídeo muito comprimido, e nenhum limiar fixo serve.

## Regra

**1. Candidatas.** A mudança é de no máximo **12**, é de no máximo **0,3** do movimento do lado mais calmo (0,1 s antes e 0,1 s depois), e o trecho parado dura no máximo **0,1 s**.

**2. Cadência.** Mudança pequena não prova cópia: a sequência de mudanças `[20, 20, 4, 20]`, que pode ser movimento lento, perdia um quadro em cada quatro. As candidatas só saem quando uma única conversão explica o clipe inteiro:

- são pelo menos **15** e **2%** do clipe; com menos, a execução não muda;
- sequências mais longas do que a conversão produz ficam (de 24 para 30 fps, duas cópias seguidas não existem): são pausas curtas;
- **cada intervalo** entre cópias é o da conversão (5 quadros de 24 para 30 fps), com até 1,5 quadro de diferença, e pelo menos metade deles com até 0,75. Um intervalo maior só vale se houver uma pausa dentro dele. A cada 100 intervalos, um pode diferir até 2,5;
- com os quadros mantidos numerados em uma taxa padrão (23,976, 24, 25, 29,97, 30, 48, 50, 59,94), a diferença entre o tempo da execução e o do vídeo varia no máximo **0,1 s** nos trechos com movimento e **0,25 s** no clipe inteiro, com as pausas;
- os tempos gravados no arquivo são os de taxa constante: cada intervalo com até 1,5 ms de diferença (o Matroska arredonda para 1 ms) e o acumulado com até 1,5 quadro.

Se há candidatas suficientes e alguma dessas condições falha, a execução é **recusada**. A primeira versão usava uma taxa média para o clipe todo: um clipe convertido só pela metade era aceito a 27 fps, com a velocidade errada nas duas metades.

**3. Cópias mais ruidosas.** Onde a cadência prevê uma cópia que falta, vale um limite mais frouxo (mudança até 20 e até 0,5 do movimento), só a um quadro da posição prevista. Isso recupera as 18 cópias que faltavam no CRF 28.

| Clipe gerado | Cópias | Removidas | Quadros reais removidos | Resultado |
|---|---:|---:|---:|---|
| 23,976 → 30, 1080p, CRF 18 | 100 | 100 | 0 | 23,976 fps |
| 23,976 → 30, 1080p, CRF 28 | 100 | 100 | 0 | 23,976 fps |
| 23,976 → 30, 1080p, CRF 34 | 100 | 0 | 0 | igual a hoje (6 candidatas) |
| 23,976 → 60, 1080p, CRF 28 | 360 | 0 | 0 | recusado |
| 25 → 30, 1080p e 720p, CRF 28 | 83 | 83 | 0 | 25 fps |
| 23,976 → 30, 360p, CRF 30 | 100 | 0 | 0 | igual a hoje (5 candidatas) |
| 23,976, sem conversão, CRF 28 | 0 | 0 | 0 | igual a hoje |

Os limites foram escolhidos nestes mesmos clipes e no `teste_partida`, então a tabela não é um teste independente.

**Folga dos limites**, em sequências sintéticas de 24 para 30 fps: passam até 8 quadros sem conversão no fim do clipe, 1 no meio, e uma pausa de até 26 quadros. Acima disso, recusa. Uma pausa de um só quadro também é recusada, por parecer uma cópia fora da cadência.

**O que continua indistinguível:** movimento real que quase para exatamente na cadência de uma conversão padrão, no clipe inteiro. `[30, 30, 30, 4, 30]` repetido por 75 quadros ou mais tem exatamente os intervalos de 24 → 30 fps e perde um quadro em cinco. A regularidade local não ajuda, porque a sequência é regular, e o tamanho da mudança também não: as cópias reais com CRF 28 mudam 8,4 (mediana), mais do que esses 4.

**Intervalos medidos.** Nos clipes gerados e aceitos, todos os intervalos são de 5 (ou 6, de 25 para 30 fps), menos um de 4 em cada clipe de 23,976. O `teste_partida` é menos regular: 184 intervalos de 5, 29 de 6, 28 de 4, um de 3 e três de 9 a 13 com pausa dentro. O de 3 fica entre os quadros 119 e 122, e as duas são cópias claras (mudanças de 2,3 e 1,4 entre movimentos de 23 a 50). **A exceção de um intervalo em 100 existe por causa dele**: sem ela, o clipe real seria recusado.

**Efeito da exigência local:** nenhum dos oito clipes gerados e nenhum dos clipes locais mudou de resultado.

## Clipes locais

| Clipe | Candidatas | Efeito |
|---|---:|---|
| `teste_partida` (30 fps), inteiro | 249 de 1.248 | 246 removidas: 1.002 quadros a 24 fps |
| Argentina × Áustria, gravação de tela curta | 28 de 139 | recusado: cadência irregular (desvio de 0,54 s) |
| Argentina × Argélia, gravação de tela | 3 nos primeiros 1.000 | nenhum |
| Noruega × França, gravação de tela | 0 nos primeiros 1.000 | nenhum |
| Um clipe do SoccerNet GSR (25 fps) | 0 de 750 | nenhum |

**O `teste_partida` inteiro continua aceito, com a pausa no fim.** Até o quadro 1140 saem as mesmas 229 cópias do A1c, e o desvio nos trechos com movimento é de 0,067 s. As pausas depois dele levam o total a 0,19 s, perto do limite de 0,25 s, e o maior erro de tempo é de 0,15 s. A primeira versão removia também o começo das duas pausas, três quadros seguidos em cada uma. Só o `teste_partida` tem lista de cópias para conferir.

As gravações de tela têm taxa variável: os tempos do arquivo se afastam até 7,9 quadros de `quadro / fps`.

**Custo:** de 11 a 21 ms por quadro em 1080p e de 3 a 7 ms em 720p, com a decodificação, no notebook. O pipeline na T4 levou de 0,75 a 1,4 s por quadro na TA-133, então a detecção custa cerca de 1% a 3%. Ficam na memória dois quadros e dois números por quadro. Clipes com mais de 1 milhão de quadros são recusados antes da leitura.

## Por que renumerar com um mapa

O contrato fixa `timestamp = frame_id / frame_rate`, o validador mede a velocidade com essa taxa, o `java_core` só soma distância e posse entre `frame_id` seguidos, e os anéis exigem um quadro do `tracking.json` para cada quadro da calibração. Simulação com o rastreamento A1c salvo e as regras reais de exportação, até o quadro 1140:

| Saída | Descartes de jogador por velocidade | Lacunas | Distância (m) |
|---|---:|---:|---:|
| Hoje (30 fps) | 730 | 566 | 1.742 |
| Repetir a posição na cópia, tempo do contrato | 770 | 637 | 1.697 |
| Regras no tempo real, numeração original, sem o que o contrato proíbe | 538 | 622 | 1.702 |
| Só quadros mantidos, na taxa do conteúdo (24 fps) | 333 | 360 | 1.851 |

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

- O pipeline completo com modelos e GPU não foi rodado com a opção. Os 333 descartes vêm do rastreamento A1c, com os mesmos quadros mantidos até o 1140.
- Nada foi comparado com gabarito de posições.
- **Movimento real ao lado de uma cópia:** se o quadro logo antes de uma cópia quase não se move, a detecção pode trocar os dois. De 24 para 30 fps, com mudanças `[4, 15]` no lugar de `[30, 4]`, sai o quadro real e a cópia fica. O número de quadros e o relógio continuam certos, mas uma imagem real se perde e a posição dela fica um quadro fora do tempo. Reproduzido em sequência sintética; não foi medido quantas vezes acontece em clipes reais.
- **A exceção de 2,5 quadros usa uma cota global:** é um intervalo a cada 100, contados no clipe inteiro, e não em cada trecho. Em um clipe longo, várias exceções podem ficar juntas no mesmo trecho; ali valem só os limites de tempo (0,1 s e 0,25 s).
- Clipes reais convertidos só em parte e trocas de cena não foram medidos: a recusa foi testada com sequências sintéticas.
