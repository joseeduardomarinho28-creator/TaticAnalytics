# Pular quadros repetidos (`--skip-repeated-frames`)

Opção **desligada por padrão** (TA-246), para vídeos baixados e gravações de tela. Quando um vídeo de 23,976 fps vira 30 fps, um quadro em cada cinco aparece duas vezes: o jogador para e depois salta, e o filtro de velocidade descarta posições certas. Com a opção, o pipeline processa o clipe sem as cópias. [Medições](../research/ta246-quadros-repetidos.md).

## Conferir um vídeo antes

Só lê o vídeo, sem modelos e sem gravar nada:

```powershell
python src/repeated_frames.py --video <clipe.mp4>
```

O comando responde uma de três coisas:

| Resposta | O que a opção faz |
|---|---|
| conversão uniforme, com a taxa do conteúdo | pula as cópias |
| poucas cópias (menos de 15 ou menos de 2%) | nada: o `tracking.json` sai igual, byte a byte, sem mapa |
| `ERROR`: há quadros parecidos, mas sem uma cadência única | **recusa**, antes de carregar os modelos |

A recusa existe porque velocidade e posse sairiam erradas. Ela acontece quando só parte do clipe foi convertida, quando a taxa é variável, quando há pausas longas ou quando os quadros parecidos são movimento lento de verdade. Rode sem a opção ou corte um trecho em que a conversão seja uniforme.

## Rodar

```powershell
python scripts/run_pipeline.py --video <clipe.mp4> --calibration <calibração do clipe original> `
  --model <pessoas.pt> --ball-model <bola.pt> --work-dir <pasta nova> `
  --output <tracking.json> --summary-json <summary.json> --skip-repeated-frames
```

- Use o vídeo e a calibração **originais**. A calibração não precisa ser refeita nem renumerada: cada quadro mantido usa a matriz do seu quadro original.
- No Colab, acrescente `--device cuda:0`. Para comparar, rode também sem a opção, com outra `--work-dir` e outro `--output`.
- `--max-frames` conta quadros do vídeo original.
- `--resume` precisa da mesma opção. A detecção é refeita na retomada.

## Comparar no Colab

O notebook [`ta246_quadros_repetidos_colab.ipynb`](../../notebooks/ta246_quadros_repetidos_colab.ipynb) roda o `teste_partida` sem e com a opção na GPU e compara as duas execuções. Ele diz quais arquivos enviar, o que a comparação sustenta e o que não sustenta. Para abrir: [colab.research.google.com](https://colab.research.google.com) → `Arquivo` → `Fazer upload de notebook`.

## O que sai

- **`tracking.json`**, no contrato de sempre, mas com `frame_id` de 1 até o número de quadros **mantidos** e `frame_rate` igual à taxa do conteúdo (ex.: 24). Assim o `java_core` calcula distância, velocidade e posse no tempo certo, sem mudança.
- **`tracking.json.<16 primeiros do SHA-256>.frame_map.json`**, o mapa. O item `k` das listas pertence ao `frame_id` `k + 1`:

| Campo | Conteúdo |
|---|---|
| `schema_version` | `1` |
| `tracking_sha256`, `video_sha256` | arquivos a que o mapa pertence |
| `original_fps`, `original_frame_count` | taxa do vídeo e quantos quadros originais foram lidos |
| `content_fps` | taxa usada no `tracking.json`: 23,976, 24, 25, 29,97, 30, 48, 50 ou 59,94 |
| `original_frames` | número do quadro original, a partir de 1, na leitura em sequência |
| `original_timestamps` | `quadro original / original_fps`, a mesma regra de tempo do contrato |

- **`repeated_frames`** no `summary.json`: cópias achadas e puladas, tempo da detecção e a maior diferença entre o tempo da execução e o do vídeo.

**Leve o mapa junto com o `tracking.json`.** Sem ele, nada no arquivo diz que os quadros foram renumerados. O nome leva o hash do conteúdo, então o mapa de uma execução nunca vale para outra. Quem ler o mapa deve tratá-lo como entrada não confiável. `load_frame_map` confere tamanho, tipos, números finitos, ordem, tempos e cadência, e compara o mapa com o `tracking.json` (hash, taxa e quadros) e com o vídeo original (hash, taxa e número de quadros). **Sem o vídeo, o mapa não é usado**, porque nada prova que os números dos quadros estão certos.

## Quem usa o mapa

| Uso | Comportamento |
|---|---|
| `identity_metrics.py` (gabarito) | exige `--video <clipe original>` nessas execuções; volta aos números originais, e a cópia recebe as posições do quadro que ela repete |
| `annotate_video.py` e `--annotate` | confere o mapa com o vídeo e desenha sobre o original, com todos os quadros; sem o mapa, recusa, porque a taxa não é a do vídeo |
| `publish_run.py` e `--publish-inbox` | confere o mapa antes de gravar qualquer coisa e recusa um mapa inválido; leva o mapa junto, avisa e publica **sem calibração**. Sem o vídeo para conferir, publica sem o mapa e sem calibração, com aviso. Se o mapa se perdeu, também não há calibração: o publicador compara a taxa do `tracking.json` com a do próprio vídeo |
| Anéis no aplicativo | **desligados** nessas partidas, com a mensagem de que não há calibração; o aplicativo ainda não lê o mapa |
| `compare_calibrations.py`, `measure_frame_stages.py` | recusam a execução, porque cruzam dados pelo quadro original |

## Limites

- **Movimento lento em cadência exata:** se um movimento real quase para em um quadro a cada cinco, durante todo o clipe, ele é igual a uma conversão de 24 para 30 fps, e esses quadros saem. O mesmo vale para as outras cadências padrão. Nenhuma medida só de imagem separa os dois casos.
- **Movimento real ao lado de uma cópia:** se o quadro logo antes de uma cópia quase não se move, a detecção pode trocar os dois. De 24 para 30 fps, com mudanças `[4, 15]` no lugar de `[30, 4]`, sai o quadro real e a cópia fica. O número de quadros e o relógio continuam certos, mas uma imagem real se perde e a posição dela fica um quadro fora do tempo.
- **A exceção de 2,5 quadros usa uma cota global:** é um intervalo a cada 100, contados no clipe inteiro, e não em cada trecho. Em um clipe longo, várias exceções podem ficar juntas no mesmo trecho; ali valem só os limites de tempo (0,1 s e 0,25 s).
- **Movimento que não muda a imagem** (jogador liso sobre fundo da mesma cor) não é visto como movimento.
- **Vídeo muito comprimido:** as cópias ficam parecidas com movimento. O clipe é recusado ou, com poucas achadas, processado como hoje.
- **Pausas:** os quadros de uma pausa ficam, menos a cópia que a própria conversão fez dentro dela. Cada quadro mantido a mais desloca o relógio, e o clipe é recusado quando o total passa de 0,25 s. A 30 fps, isso dá perto de 1 s de pausa. Corte a pausa antes. Um único quadro repetido fora da cadência também faz o clipe ser recusado.
- **O que o limite de 0,25 s garante:** a diferença entre o relógio da execução e o do vídeo varia no máximo 0,25 s entre dois quadros quaisquer do clipe. A duração e a posse total do clipe erram no máximo isso, e entre duas pausas o limite é 0,1 s. Ele **não** garante a velocidade em janelas curtas: em um trecho de 1 s, 0,1 s de diferença são 10%. O limite vale por clipe, e não se soma com a duração.
- **Trechos sem conversão:** só passam se couberem na folga de um intervalo entre cópias: um quadro no meio do clipe e até 8 nas pontas, de 24 para 30 fps.
- **23,976 ou 24 fps:** em clipes curtos não dá para distinguir. A diferença é de 0,1% no tempo.
- **Mapa perdido:** a comparação com gabarito (`identity_metrics.py`) recusa a execução quando recebe `--video`, porque a taxa não é a do vídeo. Sem o mapa **e** sem `--video`, ela não tem como perceber que os quadros foram renumerados.
- Relógio ou marca d'água que muda em todo quadro esconde as cópias: cubra com `--ignore-rect` ou use `--roi`.
