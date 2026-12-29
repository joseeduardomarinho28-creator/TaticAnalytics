# Câmera fixa automática (`fixed_camera`)

Método **experimental, opcional e desligado por padrão** (TA-222). Calibra o clipe só com as linhas brancas do campo, sem cliques. É a variante "só com linhas" da [TA-221](../research/ta221-camera-hibrida.md).

**Quando usar:** câmera principal parada, em um ponto alto atrás da lateral de baixo (`y > 68 m`), campo de 105 × 68 m e clipe sem cortes. **Fora disso, use os quadros-chave:** nos testes com outros estádios e com cortes, o método falhou, e em parte deles sem avisar.

## Como ligar

Use `configs/camera.fixed_camera.json` e **não** passe `--calibration`:

```powershell
# Só a calibração (cerca de 4 min por clipe de 1 min, em CPU)
python src/camera_motion.py --video <clipe.mp4> --config configs/camera.fixed_camera.json `
  --roi 0,60,1920,1140 --no-video --output <pasta-de-saida>

# Pipeline completo
python scripts/run_pipeline.py --video <clipe.mp4> --config configs/camera.fixed_camera.json `
  --roi 0,60,1920,1140 --model <pessoas.pt> --ball-model <bola.pt> `
  --work-dir <pasta-de-trabalho> --output <tracking.json> --write-calibration-video
```

## Como publicar no app

**O resultado só é publicado depois que você confirmar que olhou.** O método pode aceitar uma câmera errada sem dar erro.

1. Rode o pipeline como acima. Com `--publish-inbox`, `--inbox-dir` ou `--annotate`, os arquivos são gerados, mas a execução avisa `NOT PUBLISHED` e termina com código 0.
2. Assista até o fim a `<pasta-de-trabalho>/camera_motion/verification.mp4`. As linhas desenhadas precisam ficar sobre as linhas do campo no clipe todo.
3. Se estiver certo, publique com `--fixed-camera-reviewed`:

   ```powershell
   python scripts/publish_run.py --video <clipe.mp4> --tracking <tracking.json> `
     --camera-calibration <pasta-de-trabalho>\camera_motion\camera_calibration.json `
     --fixed-camera-reviewed
   ```

- A mesma opção existe em `run_pipeline.py`, para repetir a execução com `--resume`. **Não a use na primeira execução:** ainda não há nada para revisar.
- A trava também vale para um `camera_calibration.json` deste método passado com `--calibration`.
- **Registro da execução:** toda execução do `run_pipeline` grava `<tracking.json>.fixed_camera_run.json` ao lado do resultado (o nome vale para todos os métodos), com o método de calibração (`orb_keyframe`, `ground_flow`, `precomputed` para um relatório pronto, ou `fixed_camera`) e o SHA-256 do `tracking.json` gerado. Com ele, o `publish_run.py` reconhece uma execução `fixed_camera` mesmo sem o relatório da câmera.
- Um relatório deste método, inválido ou ilegível, achado ao lado do `tracking.json` ou em `work/camera_motion/`, só é ignorado quando o registro é válido, o SHA-256 bate com o `tracking.json` publicado e o método é outro. Sem registro, com o arquivo editado ou gerado por outro caminho, ou com registro malformado, a publicação continua bloqueada e a mensagem diz o arquivo. Rode o pipeline de novo, mova o relatório ou passe o certo com `--camera-calibration`. Um relatório passado assim nunca é ignorado.
- Uma execução `fixed_camera` grava também `<tracking.json>.<16 primeiros do SHA-256>.fixed_camera`, antes de o resultado aparecer. Essa marca bloqueia aquele conteúdo mesmo que outra execução no mesmo nome de saída substitua o registro. Não a apague.
- Com `--annotate`, o vídeo anotado sai ao lado do resultado, como `<nome>.annotated.mp4`. Sem `--work-dir`, a calibração é guardada ali também.
- **O que a trava não cobre:** copiar arquivos à mão para a caixa de entrada, abrir o `tracking.json` direto em um aplicativo ou levar só o `tracking.json` para outra pasta, sem os arquivos ao lado.

## Detalhes

- A `--roi` do exemplo é a dos clipes da Noruega e da Argentina. Ajuste-a ao seu vídeo e use `--ignore` para cobrir placar e marcas d'água.
- O `camera_calibration.json` gerado pode ser reaproveitado com `--calibration`, sem o `--config`.
- Para desligar, retire o `--config` ou volte `camera_motion.propagation_method` para `orb_keyframe`.

`lens_k1` precisa ficar `null`, porque o método estima a lente. Das outras opções de `camera_motion`, só `max_continuity_metres` (0,20 m) tem efeito.

## De onde vem o ponto de partida

| Item | Origem | Licença |
|---|---|---|
| Posição inicial da câmera | Dois palpites fixos no código (`LINE_STARTS`): `(52,5; 120; 35)` e `(52,5; 150; 60)` m | Código deste repositório (MIT) |
| Posição e lente do clipe | Linhas brancas de 12 quadros espalhados | Código deste repositório, com NumPy e OpenCV |
| Direção e zoom do primeiro quadro | Busca por todas as direções e zooms, só com as linhas | Idem |
| Quadros seguintes | Pose anterior movida por pontos seguidos na grama (Lucas-Kanade, LK) e reajustada às linhas | Idem |

**Nada vem da TA-65 nem do PnLCalib:** o método não usa pesos, detecções salvas nem código GPL.

Os dois palpites vieram do protótipo da TA-221. **O critério usado para escolher esses números não foi registrado**, então não dá para garantir que são independentes dos clipes medidos aqui.

## O que acontece quando falha

- **Não achou a câmera:** a execução para com erro antes de processar qualquer quadro com os detectores. Os modelos são carregados antes da calibração, então esse tempo de carga se perde. São necessários pelo menos 4 dos 12 quadros de acordo com a mesma posição. Alternativas: calibrar com quadros-chave ou passar um `camera_calibration.json` pronto. O programa não troca de método sozinho.
- **Quadro sem confiança:** fica sem matriz, com o motivo em `reason`, e sai com `entities: []`. Nada é copiado, interpolado ou suavizado.
- **Nenhum quadro aceito:** a execução para com erro.

**Retomada (`--resume`), em qualquer método:** cada lote salvo guarda o SHA-256 da lente e das matrizes que o produziram. Um relatório trocado na pasta de trabalho é recalculado. Se a calibração nova for diferente da usada nos lotes, a execução para e pede outra `--work-dir`. Pastas de trabalho criadas antes desta mudança (checkpoint v3) são incompatíveis com o formato atual (v4) e não podem ser retomadas.

## Lente (`k1`)

As matrizes valem para pixels **sem distorção**. Quem lê o arquivo precisa aplicar `lens.undistort` antes da matriz, ou `lens.distort` no caminho inverso. O contrato já previa isso, então **o formato não mudou** e os arquivos antigos continuam válidos.

| Quem usa a calibração | Como trata a lente |
|---|---|
| Filtro de campo, jogadores e bola (`pitch_filter.py`, usado por `pipeline.py`, `track_video.py` e `team_classifier.py`) | Corrige o pixel antes da matriz |
| Vídeo anotado (`annotate_video.py`) e desenho do campo (`camera_motion.py`) | Aplica a distorção na volta |
| Validação (`validate_calibration.py`) | Corrige os cliques antes da matriz |
| Publicação (`inbox_publish.py`) | Copia `lens` para `calibration.json` |
| App (`calibration.rs`, `ring-projection.ts`) | Valida `k1` e aplica a distorção nos anéis |
| `java_core` e `frontend` | Não leem a matriz; recebem posições já em metros |

O leitor agora recusa uma lente malformada (`k1` ausente vale 0, como antes; texto, `NaN` ou valor acima de 0,25 em módulo dá erro).

No tracking v2, a origem da calibração sai como `unknown`, porque a lista do contrato é fechada e não tem um valor para este método.

## Conferência com a TA-221

O código do pipeline foi rodado nos vídeos completos, sem mudar parâmetros. As matrizes são **idênticas** às congeladas na TA-221, e a avaliação dos cliques salvos da Noruega e da Argentina também.

| Clipe | Quadros aceitos | Matrizes idênticas | Pior mediana / pior clique |
|---|---:|---:|---:|
| Noruega–França, 12 quadros antigos | 1.767 de 1.767 | 1.767 | 0,14 / 0,29 m |
| Noruega–França, 3 quadros novos | (mesma execução) | | 0,14 / 0,22 m |
| Argentina–Argélia, 8 quadros | 1.789 de 1.789 | 1.789 | 0,22 / 0,55 m |
| `teste_partida`, sem cliques avaliados aqui | 1.248 de 1.248 | 1.248 | não medido |

SHA-256 dos arquivos comparados (os relatórios ficam fora do repositório):

| Clipe | Relatório da TA-221 | Relatório do pipeline |
|---|---|---|
| Noruega | `c47aa95a0db98cbcc5787f8dbe7772052326f3d6db6def5f275ebe876aec54f2` | `85790df9c307ef18d63983578236c5ddb3e7441542d197d92c30ad1ba59b0ecc` |
| Argentina | `b157367b7ab6aad9042c71d99596a43f17eb57353c99e2dc130107888e964cf6` | `8d819606451696cecf6c847720eac87cf5b6c8b21546b7d3fc6aa55f05096baa` |
| `teste_partida` | `18296ddd4c69bb06a9d1ee33542844c0dde460927cf21fcaa2b1d36b717fbfce` | `70e734f0ffd85cfd30cc3c017f0d00d1c79bcfc2711e6e9ec0b2c01b6b0cc2ef` |

O arquivo inteiro difere porque o formato do relatório é outro; a comparação foi feita matriz por matriz.

## Limites

Medições completas em [ta222-verificacoes.md](../research/ta222-verificacoes.md).

- **Pode aceitar câmera errada sem avisar.** Aconteceu em um trecho de outro estádio, com grama sintética texturizada: 113 de 750 quadros aceitos, todos errados. Olhe sempre o vídeo de verificação e desconfie de cobertura baixa. Por isso a publicação exige `--fixed-camera-reviewed`.
- **Cortes não são detectados.** Em dois de três clipes emendados, um dos lados saiu errado (até 3,5 m). Corte o vídeo antes e calibre cada trecho à parte.
- **Câmeras baixas e próximas não iniciam.** Os palpites supõem câmera a 120 m ou 150 m em `y` e 35 m ou 60 m de altura. Seis de sete trechos do SoccerNet-GSR, com câmera perto de 80 a 95 m e 8 a 17 m de altura, pararam com erro.
- **Trecho que mostra só uma área pode não iniciar.** Aconteceu com linhas desenhadas, mesmo com 20° de giro. Vendo o meio-campo, iniciou até com a câmera parada.
- **A verificação temporal não é independente.** O mesmo movimento LK inicia e confere cada quadro. Com a medida ORB, a Argentina passou em todos os quadros, e a Noruega teve 96,3% de cobertura e uma lacuna de 1,20 s, acima da meta de 0,5 s. O uso do LK foi decidido pelo José Eduardo em 22/12/2026.
- **Resolução:** o resultado se manteve em 1920 × 1080 e 1280 × 720, a partir de vídeos nítidos. Gravações em 720p com muita compressão não foram medidas.
- **Jogadores, bola e posse:** nos clipes da Noruega e da Argentina, a câmera fixa deu saída em mais quadros, mas nos quadros calibrados pelos dois métodos o número de jogadores e de quadros com bola ficou próximo. A posse só foi medida no clipe inteiro e variou entre os métodos (na Argentina, o time 2 foi de 1,89 s para 2,65 s). Não há verdade para dizer qual acerta mais. Veja a [comparação no Colab](../research/ta222-verificacoes.md#f-pipeline-completo); para repetir, o [passo a passo](colab-camera-fixa.md).
