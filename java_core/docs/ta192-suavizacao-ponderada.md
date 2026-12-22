# TA-192 ? Suaviza??o ponderada pelo tempo

## Cad?ncia dos dois clipes

Medi os deltas entre quadros consecutivos nos lotes locais `ta63/ball-speed-replay/run-A-vgjf5prt/tracking-100.json` (teste_partida) e `noruega/analise/match09/tracking.json` (Noruega?Fran?a) e nos v?deos originais correspondentes. Extra? `packet=pts_time` da primeira faixa de v?deo com FFprobe e ordenei por PTS para obter a ordem de apresenta??o. Os deltas da tabela est?o arredondados ao milissegundo.

| Clipe | Quadros | Intervalos do tracking | Intervalos dos PTS | PTS ? tracking, alinhados pelo primeiro quadro |
| --- | ---: | --- | --- | --- |
| teste_partida (30 fps) | 1.248 | 831 ? 33 ms, 416 ? 34 ms | 1.247 ? 33 ms | ?0,667 a 0 ms |
| Noruega?Fran?a (tracking a 29,075284 fps) | 1.767 | 1.071 ? 34 ms, 695 ? 35 ms | 6 ? 17 ms, 1.647 ? 33 ms, 113 ? 50 ms | ?247,133 a +54,400 ms |

Nos dois lotes, os IDs dos quadros s?o consecutivos e os timestamps e os PTS aumentam estritamente. As varia??es dos timestamps exportados cabem no arredondamento para milissegundos de uma cad?ncia uniforme. No clipe noruegu?s, 119 de 1.766 deltas dos PTS (6,74%) ficam fora do grupo de 33 ms.

A [TA-205](../../desktop-pilot/evidence/ta205.md) manteve as posi??es e trocou apenas os timestamps pelos PTS em um lote de 32 jogadores do mesmo clipe. A velocidade m?xima mudou em m?dia 0,400 km/h em valor absoluto, com m?ximo de 1,466 km/h. Para o pico de acelera??o, as diferen?as correspondentes foram 0,471 e 3,016 m/s?. Os esfor?os de acelera??o passaram de 26 para 25 e os de desacelera??o de 28 para 27. Essa medi??o compara fontes de tempo.

## Op??o de suaviza??o

O n?cleo Java aceita `new AnalyticsService(true)` e o Spring aceita `--taticanalytics.speed.time-weighted=true`. O valor padr?o ? `false`. A ativa??o por padr?o depende da aprova??o de Jos? Eduardo.

A posi??o suavizada ? a m?dia no tempo da trajet?ria interpolada linearmente. Cada trecho contribui com a ?rea de um trap?zio. A janela centrada de at? ?0,1 s encolhe simetricamente nas bordas. A primeira e a ?ltima posi??o de cada trecho conservam a coordenada observada. A integral usa somas acumuladas e dois cursores, com custo linear por trecho. Trechos monot?nicos cuja malha difere da reta entre os timestamps extremos em at? 1 ms usam a m?dia original, inclusive com o arredondamento do exportador. A integra??o respeita aus?ncias do jogador, interrup??es, timestamps n?o crescentes e intervalos acima de 0,2 s. A emiss?o de amostras e as regras de continuidade das m?tricas conservam os crit?rios anteriores.

A s?rie suavizada alimenta sprints, acelera??o e dist?ncia de alta intensidade. A dist?ncia total usa o mesmo m?todo de suaviza??o. A m?xima sustentada mant?m sua defini??o de deslocamento entre posi??es observadas em uma janela de 0,5 s (TA-140). Ponderar a suaviza??o pode mudar m?tricas derivadas com PTS irregulares. O limite da TA-190 continua relevante quando o tracking fornece uma cad?ncia nominal em vez dos PTS reais.

## Antes e depois

Carreguei cada JSON pelo `JsonFrameParser` e executei as estat?sticas padr?o de `AnalyticsService` para cada ID de jogador, com a op??o desligada e ligada. Fiz a compara??o com o tracking original e com uma c?pia local na qual apenas `frames[].timestamp` recebeu os PTS em ordem de apresenta??o. Cada linha compara os dois modos com a mesma fonte de tempo. O lote noruegu?s desta compara??o tem 31 jogadores.

| Clipe e rel?gio | Jogadores | Dist?ncia somada (m) | Maior velocidade m?xima (km/h) | Sprints somados | Jogadores com altera??o na dist?ncia |
| --- | ---: | ---: | ---: | ---: | ---: |
| teste_partida, tracking | 58 | 1.746,088065 ? 1.746,088065 | 22,226553 ? 22,226553 | 0 ? 0 | 0 |
| teste_partida, PTS | 58 | 1.746,088065 ? 1.746,088065 | 22,226553 ? 22,226553 | 0 ? 0 | 0 |
| Noruega, tracking | 31 | 914,038332 ? 914,038332 | 21,092972 ? 21,092972 | 0 ? 0 | 0 |
| Noruega, PTS | 31 | 901,460223 ? 901,842904 | 21,288153 ? 21,288153 | 0 ? 0 | 29 |

A velocidade m?xima e os sprints ficaram iguais para todos os jogadores nas quatro compara??es. Na Noruega com PTS, os IDs 24 e 27 mantiveram tamb?m a dist?ncia. O maior delta individual em valor absoluto foi de aproximadamente +0,163 m (ID 25).

| ID | Dist?ncia original (m) | Dist?ncia ponderada (m) |
| ---: | ---: | ---: |


## Verifica??o

`mvn -B test` no `java_core` passou com 506 testes. Os testes da op??o cobrem 7 m/s com timestamps de 0, 0,01 e 0,1 s, igualdade com taxa constante (incluindo arredondamento), lacunas, repeti??o de timestamp, interrup??es e bordas. As medi??es cobrem os dois clipes descritos. A aprova??o dos n?meros e a valida??o em outras partidas ficam pendentes.
