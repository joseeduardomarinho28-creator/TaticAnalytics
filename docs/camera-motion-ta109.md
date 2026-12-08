# TA-109: sessão de calibração e aceite

## Material desta sessão

A referência principal passa a ser a gravação de tela fornecida pelo usuário,
`Gravação de Tela 2026-11-24 às 23.06.05.mov`, da partida Argentina–Argélia.
O arquivo original tem 2880×1800, 1.133 quadros, duração de 32,836667 s e taxa
variável (média aproximada de 34,49 fps). Ele permanece intacto.

A preparação seleciona 30 segundos a partir de 2,8 s da gravação, remove as
barras superior e inferior com `crop=2880:1620:0:90`, preserva a proporção 16:9
e gera 1920×1080, 30 fps, 900 quadros. O início corresponde aproximadamente a
2:58 da fonte exibida pelo player, não ao antigo trecho 2:30–3:00.

```sh
ffmpeg -ss 2.8 -i "<gravacao.mov>" \
  -vf "crop=2880:1620:0:90,scale=1920:1080:flags=lanczos,fps=30" \
  -frames:v 900 -an -c:v libx264 -crf 18 -pix_fmt yuv420p \
  -movflags +faststart "<pasta-fora-do-git>/trecho_mvp.mp4"
```

Os controles ainda visíveis no começo, o ponteiro e a barra de progresso são
excluídos das correspondências por uma ROI e retângulos. Estes valores valem
somente para esta cópia normalizada: `--roi 0,0,1920,1050`,
`--ignore 1520,970,1920,1050` e `--ignore 943,650,980,695`.
O recorte não remove os painéis de LED do estádio; o módulo mascara os painéis
nas referências. Conferir as máscaras novamente se trocar o vídeo ou o recorte.

## Preparar o ambiente e os quadros

No Mac desta sessão o ambiente está em `~/.taticanalytics/ta109/venv` e os
artefatos em `~/.taticanalytics/ta109`. Os atalhos `01-calibrar.command`,
`02-validar.command` e `03-processar.command`, nessa pasta, abrem as etapas no
Terminal. As etapas de cliques podem ser interrompidas e retomadas.

Para outra máquina, usar o ambiente do pipeline descrito no README. Para
trabalhar apenas com calibração, sem instalar os modelos de detecção, basta um
ambiente Python 3.12 com os pins de NumPy e OpenCV de `requirements.txt`.
Exemplo no PowerShell, a partir de `cv_pipeline`:

```powershell
py -3.12 -m venv "$env:USERPROFILE\.taticanalytics\ta109\venv"
$python = "$env:USERPROFILE\.taticanalytics\ta109\venv\Scripts\python.exe"
& $python -m pip install numpy==2.4.6 opencv-python==4.14.0.94
$pasta = "$env:USERPROFILE\.taticanalytics\ta109"
```

Transferir a cópia normalizada do vídeo para `$pasta\trecho_mvp.mp4`. Não
transferir o ambiente virtual do Mac. No macOS/Linux, definir:

```sh
python="$HOME/.taticanalytics/ta109/venv/bin/python"
pasta="$HOME/.taticanalytics/ta109"
```

Os comandos abaixo usam a sintaxe do PowerShell; em macOS/Linux, trocar
`& $python` por `"$python"` e as barras de caminho por `/`.

```powershell
& $python src/keyframes.py extract --video "$pasta/trecho_mvp.mp4" --output "$pasta/calibration" --frames 1,91,181,271,361,451,541,631,721,811,900
& $python src/keyframes.py extract --video "$pasta/trecho_mvp.mp4" --output "$pasta/validation" --frames 46,226,406,586,766,856
& $python src/keyframes.py calibrate "$pasta/calibration" --include-skipped --include-rejected
& $python src/keyframes.py calibrate "$pasta/validation" --include-skipped --include-rejected
```

As duas extrações já foram feitas neste Mac. Não as repetir nem usar `--force`
para retomar uma sessão. Usar `calibrate` novamente: as marcações aceitas ficam
salvas no manifesto. `status <pasta>` mostra o que ainda falta.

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
6. Nos seis quadros de validação, fazer novos cliques observando a imagem.
   Não copiar coordenadas ou usar a projeção estimada como guia. Cobrir ambos
   os lados do campo quando visíveis, inclusive bordas e trechos com zoom.

## Processar e revisar

```powershell
& $python src/camera_motion.py --video "$pasta/trecho_mvp.mp4" --calibration "$pasta/calibration" --validation "$pasta/validation" --output "$pasta/result" --roi 0,0,1920,1050 --ignore 1520,970,1920,1050 --ignore 943,650,980,695
```

Os arquivos `result/verification.mp4` e `result/camera_calibration.json` mostram
as linhas/origem, referências, motivos de rejeição, métricas e intervalos sem
calibração. Inspecionar especialmente as trocas de referência e a câmera parada.

Se aparecer o aviso de lente inconclusiva, `k1=0` é uma hipótese de trabalho,
não uma medição de ausência de distorção. O relatório `lens_estimation` registra
o motivo e a comparação dos erros quando houve dados suficientes para a busca.
O método `spatial_cross_validation` ajusta cada homografia com três partições
espaciais de correspondências e mede o erro na quarta, mantendo esses conjuntos
separados. Para aceitar uma lente, exige ganho de pelo menos 5% e 0,05 pixel²
sobre zero e melhoria em pelo menos 75% das partições. Os ganhos e contagens
ficam no diagnóstico. Essas correspondências são características de imagem;
não substituem os pontos do campo marcados independentemente em metros.
Prosseguir com os cliques independentes; não declarar o aceite somente porque
o processamento terminou. Valores explícitos em `camera_motion.lens_k1` continuam
disponíveis para uma lente conhecida por outra medição.

A saída não pode apontar para o vídeo de entrada, mesmo por um link ou outro
caminho equivalente. Uma colisão é recusada antes de abrir o gravador ou o
relatório. Escolher uma pasta de resultados separada como nos exemplos acima.

Se houver lacunas, rever primeiro os cliques das referências próximas. Para
refazer uma referência, usar `calibrate ... --frames <indice>`; a ferramenta faz
backup antes da alteração. Para reforçar um trecho, escolher um novo quadro
que **não** pertença à validação e acrescentá-lo sem apagar as referências:

```powershell
& $python src/keyframes.py extract --video "$pasta/trecho_mvp.mp4" --output "$pasta/calibration" --frames <novo-indice> --append
& $python src/keyframes.py calibrate "$pasta/calibration"
```

Reprocessar após os novos cliques. Se as medições de validação forem usadas
para ajustar a solução, acrescentar outros quadros independentes para a
conferência final. Não promover um quadro da validação para referência.

## Situação e critérios de conclusão

A regressão sintética de baixo movimento usa oito cliques de calibração e
16 pontos independentes no lado oposto do campo, com estimação automática
habilitada. Contra o commit `2bf28d6`, ela reproduziu `k1=-0,12`, mediana de
4,241 m e máximo de 8,797 m. Com a detecção de ajuste inconclusivo, o mesmo
teste usa `k1=0` e mede 0,005 m e 0,011 m, respectivamente. Esses resultados
comprovam a regressão, não a precisão na gravação real.

A regressão adicional `0/8/16` usa vídeo sintético sem perdas (FFV1), oito
cliques de calibração e 16 pontos independentes. A compressão MJPG altera as
características ORB e pode esconder esse defeito. No commit `703c3bc`, o teste
aceita `k1=-0,09` e mede mediana de 3,183 m e máximo de 6,887 m. Com avaliação
espacial separada, o candidato melhora apenas 4,65% e somente 4 das 12
partições: o ajuste fica inconclusivo e usa zero como hipótese. A mediana passa
a 0,064 m e o máximo a 0,208 m. As coordenadas de validação desta regressão
são diferentes das usadas na revisão do PR; esses valores não são uma nova
medição do vídeo real.

- Preparação no macOS: 900 quadros decodificados, 30 fps, 1920×1080, 30 s.
- Nenhuma mudança de cena detectada pelo FFmpeg com limiar 0,35; isso não
  substitui assistir o clipe inteiro e confirmar a ausência de cortes/replays.
- 11 referências e 6 quadros independentes extraídos; cliques ainda pendentes.
- Precisão real e vídeo de sobreposição ainda dependem dessas marcações.
- Meta nos cliques independentes: mediana ≤ 1 m e máximo ≤ 2 m. Registrar também
  média, quantidade de pontos, quadros não avaliáveis e cobertura espacial.
- Revisar as lacunas e os saltos antes de concluir. Não aumentar o limite
  temporal somente para elevar a cobertura; documentar qualquer ajuste.
- Conferência no Windows pendente. Os comandos foram preparados, mas não
  foram executados no Windows nesta sessão.
- A medição histórica do PR #173 e os novos testes sintéticos não substituem
  a validação desta gravação. A integração com a exportação fica na TA-63.

Não versionar vídeos, quadros ou cliques. O manifesto, os hashes, o comando de
preparação e a configuração identificam o material utilizado.
