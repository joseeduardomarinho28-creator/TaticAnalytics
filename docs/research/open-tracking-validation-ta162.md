# TA-162 — Validação com rastreamento aberto

## Fontes e termos

Conferidos em 15/12/2026, antes de baixar os CSVs.

- **Metrica Sports**, Sample Game 1. O fornecedor disponibiliza a amostra anonimizada para avaliação e exploração pela comunidade de análise de futebol. Pede uso responsável e reconhecimento da fonte em usos públicos. O repositório não apresenta uma licença geral explícita. Usamos somente os dois CSVs de rastreamento localmente e publicamos resultados agregados com crédito à Metrica Sports. [Termos e descrição da amostra](https://github.com/metrica-sports/sample-data/blob/e706dd506b360d69d9d123d5b8026e7294b13996/README.md#legal-stuff)
- **SkillCorner Open Data** é uma alternativa de rastreamento por transmissão, publicada com licença MIT e aviso de copyright de SkillCorner. A licença permite uso e exige preservar o aviso em cópias ou porções substanciais. A fonte foi avaliada pelos termos, sem baixar partidas. [Dados e documentação](https://github.com/SkillCorner/opendata) · [Licença MIT](https://github.com/SkillCorner/opendata/blob/master/LICENSE)
- **kloppy 3.19.1**, BSD-3-Clause, usado no ambiente local de desenvolvimento. A licença permite uso e redistribuição sob condições de preservação de avisos e veda endosso sem autorização. [Licença](https://github.com/PySport/kloppy/blob/master/LICENSE) · [Leitor CSV](https://kloppy.pysport.org/reference/providers/metrica/#kloppy.metrica.load_tracking_csv)

## Conversão

- O CSV usa coordenadas normalizadas de 0 a 1, origem no canto superior esquerdo, x ao longo dos 105 m e y ao longo dos 68 m. O leitor CSV do kloppy entrega y invertido. O conversor usa x × 105 e (1 − y) × 68 e arredonda para centésimos de metro. A conferência direta do primeiro quadro do CSV deu (47,75 m, 26,32 m) para a bola e (0,09 m, 32,80 m) para o primeiro jogador, iguais ao JSON.
- O kloppy usa 25 fps para esse formato. Conferimos o relógio dos primeiros 250 registros contra o CSV, com passo de 0,04 s. O conversor mantém cada quadro do intervalo, renumera a partir de 1 e grava frame_id / fps em segundos com precisão de milissegundos. Os 250 quadros cobrem 9,96 s entre a primeira e a última amostra. A resolução 1920 × 1080 foi escolhida como metadado de preenchimento porque os CSVs não trazem o vídeo ou sua resolução.
- Mandante vira time 1 e visitante, time 2. IDs de jogador partem de 1 e seguem a primeira observação válida por par (time, ID de origem), logo podem variar entre recortes. O conversor imprime o mapa local. A bola usa ID 0 e time nulo. A fonte CSV fornece uma bola duplicada entre os arquivos, que o kloppy combina, e nenhuma trilha de árbitro.
- Pontos ausentes, não finitos ou fora do campo ficam de fora, sem interpolação. A linha de um quadro ausente em ambos os CSVs vira um quadro vazio se estiver entre os extremos observados do recorte. O caminho foi feito para um par de CSVs Metrica sincronizados e um recorte de um único período. Uma discrepância entre os arquivos pode fazer o kloppy rejeitar a leitura.

## Resultados

A execução principal usou os quadros de origem **17–266**. O validador v1 terminou com código 0, quatro avisos de posições repetidas e zero erros. O Java leu 5.719 observações sem ajustar ou descartar entidades. O recorte contém 22 IDs de jogador e um de bola. O conversor encontrou 31 pontos indisponíveis ou inválidos entre as observações apresentadas pelo kloppy, que já omite os NaN da primeira coordenada.

O script de referência lê o JSON v1 com a biblioteca padrão do Python. Separa sequências pelo índice dos quadros e soma distâncias euclidianas. A 25 fps, a distância do Core usa uma média centrada de cinco pontos no interior da sequência (±0,08 s dentro da meia janela de 0,1 s), reduzida simetricamente nos extremos. A referência calcula também o comprimento sem suavização. Para velocidade máxima, usa o deslocamento em linha reta a 13 intervalos de cada origem (0,52 s), o menor intervalo disponível acima de 0,5 s. A velocidade está em m/s e o fator para km/h é 3,6.

| ID v1 | Distância bruta (m) | Distância ref. (m) | Distância Java (m) | Velocidade ref. (m/s) | Velocidade Java (m/s) | Tempo no mapa (s) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 5,343623 | 5,279887 | 5,279887 | 1,138520 | 1,138520 | 8,68 |
| 2 | 39,542727 | 39,499917 | 39,499917 | 5,801608 | 5,801608 | 9,96 |
| 19 | 45,525135 | 45,500978 | 45,500978 | 6,322918 | 6,322918 | 9,96 |

Para os 22 jogadores, as diferenças absolutas máximas foram 2,84e−14 m e 5,33e−15 m/s, abaixo da tolerância de 1e−9 nas unidades de cada métrica. A suavização encurta os exemplos da tabela ao reduzir oscilações e curvas. A diferença em relação à distância bruta decorre do método e o acordo numérico entre implementações mede consistência sobre a mesma entrada arredondada.

O mapa de calor foi verificado célula por célula, em 22 grades de 8 × 15. A referência atribui 0,04 s à célula da posição inicial de cada par consecutivo de observações do jogador. Linhas seguem y e colunas seguem x, com as bordas finais na última célula. O maior erro por célula foi 1,67e−15 s. A diferença de 1,28 s entre o tempo do ID 1 e a cobertura máxima é consistente com a ausência de posições dentro dos limites do campo.

O recorte inicial (quadros 1–250) teve ainda 16 violações do limite de 100 km/h para a bola, com pico implícito de 411,97 km/h entre quadros. Mantivemos as leituras no teste e escolhemos o quadro 17 para iniciar a execução principal depois das transições rejeitadas. O Java aceitou o recorte inicial e os resultados dos jogadores também concordaram. Em uma cópia local desse recorte, esvaziamos o quadro 125 para testar uma lacuna interna. Os máximos foram 2,13e−14 m, 5,33e−15 m/s e 1,55e−15 s por célula. O tempo do ID 2 caiu de 9,96 para 9,88 s pelos dois intervalos perdidos.

O teste cobre ingestão, métricas e distribuição espacial da grade em um trecho curto, com o classificador opcional de interrupções desativado como no leitor padrão e todos os quadros classificados como IN_PLAY. Ficam em aberto a aparência do mapa na interface, a validação de interrupções reais, a acurácia absoluta das coordenadas em relação às posições físicas e a generalização para outras partidas, fornecedores ou taxas. A referência usa os pontos arredondados do JSON. A posição da bola e dos jogadores não estabelece verdade-terreno para posse ou passes.

## Reprodução em PowerShell

Use Python 3.12, JDK 17 e Maven. Guarde os arquivos de origem e os resultados fora do checkout. Leia os termos acima antes de obter a amostra.

~~~powershell
$d = Join-Path $env:TEMP ta162-tracking
New-Item -ItemType Directory -Force $d | Out-Null
$revision = 'e706dd506b360d69d9d123d5b8026e7294b13996'
$base = "https://raw.githubusercontent.com/metrica-sports/sample-data/$revision/data/Sample_Game_1"
foreach ($team in 'Home','Away') {
    curl.exe -fsSL "$base/Sample_Game_1_RawTrackingData_${team}_Team.csv" -o "$d/$team.csv"
    if ($LASTEXITCODE) { throw "Falha ao baixar $team.csv" }
}
Get-FileHash "$d/Home.csv","$d/Away.csv"
python -m venv "$d/venv"
& "$d/venv/Scripts/python.exe" -m pip install kloppy==3.19.1
& "$d/venv/Scripts/python.exe" scripts/metrica_to_v1.py "$d/Home.csv" "$d/Away.csv" "$d/clip.json" --start 17 --count 250 --resolution 1920 1080
python cv_pipeline/src/validate_output.py "$d/clip.json"
mvn -q -f java_core/pom.xml test dependency:build-classpath "-Dmdep.outputFile=target/ta162-classpath.txt"
$cp = "java_core/target/classes;$(Get-Content java_core/target/ta162-classpath.txt -Raw)"
java --class-path "$cp" scripts/TrackingMetricsProbe.java "$d/clip.json" "$d/core.json"
python scripts/compare_tracking_metrics.py "$d/clip.json" "$d/core.json"
~~~

SHA-256 de Home.csv: 0a3d0eff7785950379c587d3597b86a2d91c2492281b4652e1abb97c99b6b364. SHA-256 de Away.csv: 0a3df68a92af0290ede472e62de3b6489ddee29223da09bdf0cf76c8e0ab0618.

Para reproduzir a anomalia e a lacuna, exporte com --start 1 e repita o validador e a comparação. Em seguida gere uma cópia com o quadro 125 vazio e passe-a ao mesmo Java e à mesma comparação.

~~~powershell
python -c "import json,sys; from pathlib import Path; p=Path(sys.argv[1]); d=json.loads((p/'clip.json').read_text()); d['frames'][124]['entities']=[]; (p/'gap.json').write_text(json.dumps(d), encoding='utf-8')" "$d"
java --class-path "$cp" scripts/TrackingMetricsProbe.java "$d/gap.json" "$d/gap-core.json"
python scripts/compare_tracking_metrics.py "$d/gap.json" "$d/gap-core.json"
~~~

A suíte Maven do Java Core passou com 314 testes. Os comandos de pesquisa rodaram em CPU local.
