# TA-192 · Suavização ponderada pelo tempo

## Cadência dos dois clipes

Medi os deltas entre quadros consecutivos nos lotes locais `ta63/ball-speed-replay/run-A-vgjf5prt/tracking-100.json` (teste_partida) e `noruega/analise/match09/tracking.json` (Noruega–França) e nos vídeos originais correspondentes. Extraí `packet=pts_time` da primeira faixa de vídeo com FFprobe e ordenei por PTS para obter a ordem de apresentação. Os deltas da tabela estão arredondados ao milissegundo.

| Clipe | Quadros | Intervalos do tracking | Intervalos dos PTS | PTS − tracking, alinhados pelo primeiro quadro |
| --- | ---: | --- | --- | --- |
| teste_partida (30 fps) | 1.248 | 831 × 33 ms, 416 × 34 ms | 1.247 × 33 ms | −0,667 a 0 ms |
| Noruega–França (tracking a 29,075284 fps) | 1.767 | 1.071 × 34 ms, 695 × 35 ms | 6 × 17 ms, 1.647 × 33 ms, 113 × 50 ms | −247,133 a +54,400 ms |

Nos dois lotes, os IDs dos quadros são consecutivos e os timestamps e os PTS aumentam estritamente. As variações dos timestamps exportados cabem no arredondamento para milissegundos de uma cadência uniforme. No clipe norueguês, 119 de 1.766 deltas dos PTS (6,74%) ficam fora do grupo de 33 ms.

A [TA-205](../../desktop-pilot/evidence/ta205.md) manteve as posições e trocou apenas os timestamps pelos PTS em um lote de 32 jogadores do mesmo clipe. A velocidade máxima mudou em média 0,400 km/h em valor absoluto, com máximo de 1,466 km/h. Para o pico de aceleração, as diferenças correspondentes foram 0,471 e 3,016 m/s². Os esforços de aceleração passaram de 26 para 25 e os de desaceleração de 28 para 27. Essa medição compara fontes de tempo.

## Opção de suavização

O núcleo Java aceita `new AnalyticsService(true)` e o Spring aceita `--taticanalytics.speed.time-weighted=true`. O valor padrão é `false`. A ativação por padrão depende da aprovação de José Eduardo.

A posição suavizada é a média no tempo da trajetória interpolada linearmente. Cada trecho contribui com a área de um trapézio. A janela centrada de até ±0,1 s encolhe simetricamente nas bordas. A primeira e a última posição de cada trecho conservam a coordenada observada. A integral usa somas acumuladas e dois cursores, com custo linear por trecho. Trechos monotônicos cuja malha difere da reta entre os timestamps extremos em até 1 ms usam a média original, inclusive com o arredondamento do exportador. A integração respeita ausências do jogador, interrupções, timestamps não crescentes e intervalos acima de 0,2 s. Chamadas diretas ao núcleo com a opção ligada tratam coordenadas não finitas como ausência do jogador no quadro. Em um intervalo acima de 0,2 s entre quadros consecutivos com dados válidos, a suavização separa os trechos e a série conserva a amostra de velocidade do intervalo.

A série suavizada alimenta sprints, aceleração e distância de alta intensidade. A distância total usa o mesmo método de suavização. A máxima sustentada mantém sua definição de deslocamento entre posições observadas em uma janela de 0,5 s (TA-140). Ponderar a suavização pode mudar métricas derivadas com PTS irregulares. O limite da TA-190 continua relevante quando o tracking fornece uma cadência nominal em vez dos PTS reais.

## Antes e depois

Carreguei cada JSON pelo `JsonFrameParser` e executei as estatísticas padrão de `AnalyticsService` para cada ID de jogador, com a opção desligada e ligada. Fiz a comparação com o tracking original e com uma cópia local na qual apenas `frames[].timestamp` recebeu os PTS em ordem de apresentação. Cada linha compara os dois modos com a mesma fonte de tempo. O lote norueguês desta comparação tem 31 jogadores.

| Clipe e relógio | Jogadores | Distância somada (m) | Maior velocidade máxima (km/h) | Sprints somados | Jogadores com alteração na distância |
| --- | ---: | ---: | ---: | ---: | ---: |
| teste_partida, tracking | 58 | 1.746,088065 → 1.746,088065 | 22,226553 → 22,226553 | 0 → 0 | 0 |
| teste_partida, PTS | 58 | 1.746,088065 → 1.746,088065 | 22,226553 → 22,226553 | 0 → 0 | 0 |
| Noruega, tracking | 31 | 914,038332 → 914,038332 | 21,092972 → 21,092972 | 0 → 0 | 0 |
| Noruega, PTS | 31 | 901,460223 → 901,842904 | 21,288153 → 21,288153 | 0 → 0 | 29 |

A velocidade máxima e os sprints ficaram iguais para todos os jogadores nas quatro comparações. A tabela mostra os 29 jogadores cuja distância mudou na Noruega com PTS. Os IDs 24 e 27 mantiveram a distância. A maior variação foi de aproximadamente +0,163 m (ID 25).

| ID | Distância original (m) | Distância ponderada (m) |
| ---: | ---: | ---: |
| 1 | 49,110516 | 49,033404 |
| 2 | 42,756091 | 42,743368 |
| 3 | 37,316858 | 37,346412 |
| 4 | 27,025144 | 26,931230 |
| 5 | 32,145068 | 32,191841 |
| 6 | 36,634427 | 36,568210 |
| 7 | 1,181582 | 1,137328 |
| 8 | 56,443708 | 56,548866 |
| 9 | 20,254097 | 20,276628 |
| 10 | 31,063381 | 31,045885 |
| 11 | 45,375727 | 45,464743 |
| 12 | 39,927769 | 39,868733 |
| 13 | 46,263567 | 46,231504 |
| 14 | 37,927936 | 37,959808 |
| 15 | 49,190314 | 49,126858 |
| 16 | 51,940748 | 51,990852 |
| 17 | 38,471405 | 38,497698 |
| 18 | 30,813282 | 30,793589 |
| 19 | 44,836023 | 44,861843 |
| 20 | 46,391086 | 46,460122 |
| 21 | 14,865970 | 14,889831 |
| 22 | 36,626965 | 36,713599 |
| 23 | 0,330568 | 0,319893 |
| 25 | 37,493883 | 37,657302 |
| 26 | 20,872366 | 20,893444 |
| 28 | 7,828686 | 7,913241 |
| 29 | 9,970114 | 9,987859 |
| 30 | 3,555363 | 3,540419 |
| 31 | 1,352364 | 1,353181 |

## Verificação

`mvn -B test` no `java_core` passou com 510 testes. Os testes da opção cobrem 7 m/s com timestamps de 0, 0,01 e 0,1 s, igualdade com taxa constante (incluindo aceleração e distância de alta intensidade), lacunas de quadro e de tempo, timestamps repetidos, timestamps e coordenadas não finitos, interrupções e bordas. As medições cobrem os dois clipes descritos. A aprovação dos números e a validação em outras partidas ficam pendentes.
