# TA-109: sessão de calibração e aceite

## Material oficial desta sessão

A referência principal da TA-109 é o clipe canônico do projeto, `teste_partida.mp4`
(definido na TA-118 em [`cv_pipeline/docs/inputs.md`](../cv_pipeline/docs/inputs.md)):
1920×1080, 30 fps (H.264), 41,6 s, 1.248 quadros, câmera móvel, com marca d'água do
gravador de tela e SHA-256 `60d716347f9c3c6334b74b3400df51de056f19bdf4bdc46f7fc0b339e147b3ab`.
O vídeo e os quadros extraídos permanecem **fora do Git** (a pasta de calibração é
tratada como somente leitura por `camera_motion.py`).

Os 12 quadros-chave calibrados à mão ficam em `~/.taticanalytics/calibration/teste_partida`
(índices `1, 114, 228, 341, 454, 568, 681, 795, 908, 1021, 1135, 1248`).

A borda do gravador e a marca d'água são excluídas das correspondências por uma ROI e
retângulos ignorados. Estes valores valem especificamente para `teste_partida.mp4`:
`--roi 100,58,1820,1022`, `--ignore 1510,955,1800,1035` e `--ignore 1795,860,1824,940`.
O módulo mascara separadamente os painéis de LED do estádio nos quadros-chave. Conferir
as máscaras novamente se trocar o vídeo ou o recorte.

## Preparar o ambiente e os quadros

Para rodar o pipeline completo, usar o ambiente descrito em
[`cv_pipeline/README.md`](../cv_pipeline/README.md). Para trabalhar apenas com
calibração, sem instalar os modelos de detecção, basta um ambiente Python 3.12 com os
pins de NumPy e OpenCV de `cv_pipeline/requirements.txt`. Exemplo no PowerShell, a
partir de `cv_pipeline`:

```powershell
py -3.12 -m venv "$env:USERPROFILE\.taticanalytics-venv-calib"
$python = "$env:USERPROFILE\.taticanalytics-venv-calib\Scripts\python.exe"
& $python -m pip install numpy==2.4.6 opencv-python==4.14.0.94
$clip = "$env:USERPROFILE\Downloads\teste_partida.mp4"
$calib = "$env:USERPROFILE\.taticanalytics\calibration\teste_partida"
$valid = "$env:USERPROFILE\.taticanalytics\calibration\teste_partida_validacao"
$out = "$env:USERPROFILE\.taticanalytics\camera_motion\teste_partida"
```

No macOS/Linux, definir os caminhos equivalentes com `$HOME` e trocar `& $python` por
`"$python"` e as barras por `/`. Não transferir ambientes virtuais entre sistemas
operacionais.

Os 12 quadros-chave de referência já foram extraídos e calibrados em `$calib`. Não
repetir a extração nem usar `--force` para retomar uma sessão: as marcações aceitas
ficam salvas no `manifest.json`, e `status <pasta>` mostra o que ainda falta. Para
preparar uma pasta separada de validação independente sobre `teste_partida.mp4`
(escolhendo índices que **não** coincidam com os 12 quadros-chave):

```powershell
& $python src/keyframes.py extract --video "$clip" --output "$valid" --frames 57,284,511,738,965,1191
& $python src/keyframes.py calibrate "$valid" --include-skipped --include-rejected
```

## Como marcar

1. Consultar o mapa numerado mostrado pela ferramenta e escolher 6–8 pontos
   realmente visíveis. Preferir quinas e interseções, distribuídas pela imagem.
2. Quando a grande área esquerda estiver visível, combinar suas quinas com as
   interseções do meio-campo e do círculo central. Quando o enquadramento mudar,
   escolher as referências visíveis da área direita. Não clicar pontos ocultos.
3. Não confundir o início do arco, a quina da área e a marca do pênalti. O centro
   da caixa do jogador não é um ponto de referência do campo.
4. Usar o zoom da ferramenta para clicar no centro das linhas. Conferir os
   nomes e a ordem dos pontos; desfazer cliques quando necessário.
5. Aceitar somente depois de conferir as linhas sobrepostas e a orientação da
   origem `(0,0)`. Se faltarem referências nítidas, pular o quadro para revisão.
6. Nos quadros de validação independente, fazer novos cliques observando a imagem.
   Não copiar coordenadas ou usar a projeção estimada como guia. Cobrir ambos
   os lados do campo quando visíveis, inclusive bordas e trechos com zoom.

## Processar e revisar

Comando oficial em `teste_partida.mp4` (acrescentar `--validation "$valid"` quando os
cliques independentes estiverem prontos):

```powershell
& $python src/camera_motion.py --video "$clip" `
  --calibration "$calib" `
  --output "$out" `
  --roi 100,58,1820,1022 --ignore 1510,955,1800,1035 --ignore 1795,860,1824,940
```

Os arquivos `verification.mp4` e `camera_calibration.json` na pasta de saída mostram
as linhas/origem, referências, motivos de rejeição, métricas e intervalos sem
calibração. Inspecionar especialmente as trocas de referência e a câmera parada.

Se aparecer o aviso de lente inconclusiva, `k1=0` é uma hipótese de trabalho,
não uma medição de ausência de distorção. O relatório `lens_estimation` registra
o motivo e a comparação dos erros quando houve dados suficientes para a busca.
O método `spatial_cross_validation` ajusta cada homografia com três partições
espaciais de correspondências e mede o erro na quarta, mantendo esses conjuntos
separados, a partir de pelo menos um par qualificado (quatro partições espaciais
completas, permitindo estimar também com dois quadros-chave). Para aceitar uma
lente, exige ganho de pelo menos 5% e 0,05 pixel² sobre zero e melhoria em pelo
menos 75% das partições — ou 4/4 partições (100%) quando há apenas um par
qualificado, caso em que todas as partições vêm do mesmo par de imagens e o
módulo emite aviso no `stderr` por ser menos robusto (em `teste_partida.mp4`,
pares isolados com movimento variam entre `-0,04` e `-0,05` contra `-0,03` com
12 quadros-chave, enquanto pares de baixo movimento ficam inconclusivos em
`k1=0`; preferir ≥3 quadros-chave com movimento de câmera ou `lens_k1`
explícito). Os ganhos e contagens ficam no diagnóstico. Essas
correspondências são características de imagem; não substituem os pontos do campo
marcados independentemente em metros. Prosseguir com os cliques independentes;
não declarar o aceite somente porque o processamento terminou. Valores explícitos
em `camera_motion.lens_k1` continuam disponíveis para uma lente conhecida por
outra medição.

A saída não pode apontar para o vídeo de entrada, para arquivos das pastas de
calibração ou validação nem para o arquivo de `--config`, mesmo por link simbólico,
hard link ou outro caminho equivalente. Uma colisão é recusada antes de carregar
os quadros-chave ou abrir o gravador/relatório. Quando `--validation` é informado,
o manifesto, o hash do vídeo, a disjunção em relação aos quadros-chave e a
integridade dos arquivos de validação são verificados antes do processamento do
vídeo. Escolher uma pasta de resultados separada como nos exemplos acima.

A verificação temporal compara a continuidade entre quadros consecutivos sem
afrouxar `max_continuity_metres` (0,20 m por padrão) e **nunca** anula um
quadro-chave calibrado à mão. O resgate de vizinhos vale apenas em picos
isolados flanqueados por trechos limpos corroborados (ou ancorados em
quadros-chave manuais) que concordam na ponte dentro do limite; em transições
ambíguas, degraus reais ou rajadas de saltos repetidos, ambas as pontas não
manuais e ilhas curtas não corroboradas são descartadas.

Se houver lacunas, rever primeiro os cliques das referências próximas. Para
refazer uma referência, usar `calibrate ... --frames <indice>`; a ferramenta faz
backup antes da alteração. Para reforçar um trecho, escolher um novo quadro
que **não** pertença à validação e acrescentá-lo sem apagar as referências:

```powershell
& $python src/keyframes.py extract --video "$clip" --output "$calib" --frames <novo-indice> --append
& $python src/keyframes.py calibrate "$calib"
```

Reprocessar após os novos cliques. Se as medições de validação forem usadas
para ajustar a solução, acrescentar outros quadros independentes para a
conferência final. Não promover um quadro da validação para referência.

## Situação e critérios de conclusão

No clipe oficial `teste_partida.mp4`, com os 12 quadros-chave calibrados e as
máscaras `--roi`/`--ignore` documentadas acima:

- Lente estimada automaticamente: `k1 = -0,03` (`status=estimated`, 15 pares,
  52/60 partições melhoradas, ganho de 0,834 pixel² / 21,8%).
- Cobertura: **1.240 / 1.248** quadros calibrados e **8** descartados pela
  verificação temporal (`[26, 27, 124, 125, 139, 140, 1079, 1106]`; nenhum
  quadro-chave descartado). Nenhuma transição acima de 0,20 m sobrevive após a
  rejeição.
- Deriva leave-one-out: cliques mediana **0,185 m**, média **0,197 m**, máximo
  **0,544 m** (91 pontos); pontos visíveis mediana **0,104 m**, média **0,138 m**,
  máximo **0,817 m** (228 pontos). Os números completos (incluindo alternados)
  estão em [`cv_pipeline/README.md`](../cv_pipeline/README.md#calibração-com-a-câmera-em-movimento-ta-109).
- Cliques independentes de validação (`--validation`) sobre `teste_partida.mp4`
  ainda estão pendentes; a deriva acima não substitui a validação independente.

Regressões sintéticas mantidas nos testes automatizados:

- A regressão sintética de baixo movimento usa oito cliques de calibração e
  16 pontos independentes no lado oposto do campo, com estimação automática
  habilitada. Contra o commit `2bf28d6`, ela reproduziu `k1=-0,12`, mediana de
  4,241 m e máximo de 8,797 m. Com a detecção de ajuste inconclusivo, o mesmo
  teste usa `k1=0` e mede 0,005 m e 0,011 m, respectivamente. Esses resultados
  comprovam a regressão, não a precisão na gravação real.
- A regressão adicional `0/8/16` usa vídeo sintético sem perdas (FFV1), oito
  cliques de calibração e 16 pontos independentes. A compressão MJPG altera as
  características ORB e pode esconder esse defeito. No commit `703c3bc`, o teste
  aceita `k1=-0,09` e mede mediana de 3,183 m e máximo de 6,887 m. Com avaliação
  espacial separada, o candidato melhora apenas 4,65% e somente 4 das 12
  partições: o ajuste fica inconclusivo e usa zero como hipótese. A mediana passa
  a 0,064 m e o máximo a 0,208 m. As coordenadas de validação desta regressão
  são diferentes das usadas na revisão do PR; esses valores não são uma nova
  medição do vídeo real.

Critérios para declarar o aceite:

- Meta nos cliques independentes (`--validation`): mediana ≤ 1 m e máximo ≤ 2 m.
  Registrar também média, quantidade de pontos, quadros não avaliáveis e
  cobertura espacial.
- Revisar as lacunas e os saltos no `verification.mp4` antes de concluir. Não
  aumentar `max_continuity_metres` somente para elevar a cobertura; documentar
  qualquer ajuste.
- Os testes sintéticos e a deriva leave-one-out não substituem a validação com
  cliques independentes no clipe oficial. A integração com a exportação fica na
  TA-63.

Não versionar vídeos, quadros ou cliques. O manifesto, os hashes, o comando de
preparação e a configuração identificam o material utilizado.

## Procedimento opcional: gravação alternativa (Argentina–Argélia, de Bruno)

O roteiro abaixo registra o procedimento opcional usado na gravação de tela
adicional fornecida por Bruno (`Gravação de Tela 2026-11-24 às 23.06.05.mov`,
partida Argentina–Argélia). Ele **não** substitui o clipe oficial
`teste_partida.mp4`; ROI, retângulos ignorados e índices de quadro desta seção
valem somente para a cópia normalizada desse arquivo.

O arquivo original tem 2880×1800, 1.133 quadros, duração de 32,836667 s e taxa
variável (média aproximada de 34,49 fps). Ele permanece intacto. A preparação
seleciona 30 segundos a partir de 2,8 s da gravação, remove as barras superior
e inferior com `crop=2880:1620:0:90`, preserva a proporção 16:9 e gera
1920×1080, 30 fps, 900 quadros. O início corresponde aproximadamente a 2:58 da
fonte exibida pelo player, não ao antigo trecho 2:30–3:00:

```sh
ffmpeg -ss 2.8 -i "<gravacao.mov>" \
  -vf "crop=2880:1620:0:90,scale=1920:1080:flags=lanczos,fps=30" \
  -frames:v 900 -an -c:v libx264 -crf 18 -pix_fmt yuv420p \
  -movflags +faststart "<pasta-fora-do-git>/trecho_mvp.mp4"
```

Os controles ainda visíveis no começo, o ponteiro e a barra de progresso são
excluídos das correspondências com `--roi 0,0,1920,1050`,
`--ignore 1520,970,1920,1050` e `--ignore 943,650,980,695` (válidos somente
para essa cópia normalizada). O recorte não remove os painéis de LED do
estádio; o módulo os mascara nas referências.

No Mac dessa sessão opcional, o ambiente fica em `~/.taticanalytics/ta109/venv`
e os artefatos em `~/.taticanalytics/ta109`, com os atalhos
`01-calibrar.command`, `02-validar.command` e `03-processar.command` abrindo as
etapas no Terminal (as etapas de cliques podem ser interrompidas e retomadas).
No PowerShell, definir `$pasta = "$env:USERPROFILE\.taticanalytics\ta109"` e
transferir a cópia normalizada para `$pasta\trecho_mvp.mp4` (no macOS/Linux,
usar `python="$HOME/.taticanalytics/ta109/venv/bin/python"` e
`pasta="$HOME/.taticanalytics/ta109"`):

```powershell
& $python src/keyframes.py extract --video "$pasta/trecho_mvp.mp4" --output "$pasta/calibration" --frames 1,91,181,271,361,451,541,631,721,811,900
& $python src/keyframes.py extract --video "$pasta/trecho_mvp.mp4" --output "$pasta/validation" --frames 46,226,406,586,766,856
& $python src/keyframes.py calibrate "$pasta/calibration" --include-skipped --include-rejected
& $python src/keyframes.py calibrate "$pasta/validation" --include-skipped --include-rejected
& $python src/camera_motion.py --video "$pasta/trecho_mvp.mp4" --calibration "$pasta/calibration" --validation "$pasta/validation" --output "$pasta/result" --roi 0,0,1920,1050 --ignore 1520,970,1920,1050 --ignore 943,650,980,695
```

Observações registradas nessa preparação opcional (macOS):

- 900 quadros decodificados, 30 fps, 1920×1080, 30 s.
- Nenhuma mudança de cena detectada pelo FFmpeg com limiar 0,35; isso não
  substitui assistir ao clipe inteiro e confirmar a ausência de cortes/replays.
- 11 referências e 6 quadros independentes extraídos; cliques, precisão real e
  vídeo de sobreposição ainda pendentes nessa gravação alternativa.
