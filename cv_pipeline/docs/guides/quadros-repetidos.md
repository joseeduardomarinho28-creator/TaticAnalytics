# Pular quadros repetidos (`--skip-repeated-frames`)

Opção **desligada por padrão** (TA-246), para vídeos baixados e gravações de tela. Quando um vídeo de 23,976 fps vira 30 fps, um quadro em cada cinco aparece duas vezes: o jogador para e depois salta, e o filtro de velocidade descarta posições certas. Com a opção, o pipeline processa o clipe sem as cópias. [Medições](../research/ta246-quadros-repetidos.md).

## Conferir um vídeo antes

Só lê o vídeo, sem modelos e sem gravar nada:

```powershell
python src/repeated_frames.py --video <clipe.mp4>
```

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

## O que sai

- **`tracking.json`**, no contrato de sempre, mas com `frame_id` de 1 até o número de quadros **mantidos** e `frame_rate` igual à taxa do conteúdo (ex.: 24,01). Assim o `java_core` calcula distância, velocidade e posse no tempo certo, sem mudança.
- **`tracking.json.<16 primeiros do SHA-256>.frame_map.json`**, o mapa. O item `k` das listas pertence ao `frame_id` `k + 1`:

| Campo | Conteúdo |
|---|---|
| `schema_version` | `1` |
| `tracking_sha256`, `video_sha256` | arquivos a que o mapa pertence |
| `original_fps`, `original_frame_count` | taxa do vídeo e quantos quadros originais foram lidos |
| `content_fps` | taxa usada no `tracking.json` |
| `original_frames` | número do quadro original, a partir de 1, na leitura em sequência |
| `original_timestamps` | `quadro original / original_fps`, a mesma regra de tempo do contrato |

- **`repeated_frames`** no `summary.json`: cópias achadas, puladas, tempo da detecção e a maior diferença entre o tempo da execução e o do vídeo.

**Leve o mapa junto com o `tracking.json`.** Sem ele, nada no arquivo diz que os quadros foram renumerados. O nome leva o hash do conteúdo, então o mapa de uma execução nunca vale para outra. Quem ler o mapa deve tratá-lo como entrada não confiável: `load_frame_map` confere tamanho, hash, tipos, limites e ordem.

Vídeo sem cópias, ou com menos de 2% delas, dá o mesmo `tracking.json`, byte a byte, e não gera mapa.

## Quem usa o mapa

| Uso | Comportamento |
|---|---|
| `identity_metrics.py` (gabarito) | volta aos números originais; a cópia recebe as posições do quadro que ela repete |
| `annotate_video.py` e `--annotate` | desenha sobre o vídeo original, com todos os quadros |
| `publish_run.py` e `--publish-inbox` | leva o mapa junto, avisa e publica **sem calibração** |
| Anéis no aplicativo | **desligados** nessas partidas, com a mensagem de que não há calibração; o aplicativo ainda não lê o mapa |
| `compare_calibrations.py`, `measure_frame_stages.py` | recusam a execução, porque cruzam dados pelo quadro original |

## Limites

- **Vídeo muito comprimido:** parte das cópias passa despercebida e continua no resultado, como hoje. Em cópias geradas em 1080p, foram achadas 80 de 100 com CRF 28 e 7 de 100 com CRF 34.
- **Uma taxa só para o clipe:** em trechos pausados, de taxa variável ou com cópias só em parte do vídeo, a velocidade fica aproximada. O resumo avisa quando os tempos se afastam mais de 0,25 s.
- **Paradas de mais de 0,1 s ficam inteiras**, porque podem ser pausa ou cena parada.
- O tempo vem do número do quadro e da taxa média, como no resto do pipeline, e não dos tempos gravados no arquivo.
- Relógio ou marca d'água que muda em todo quadro esconde as cópias: cubra com `--ignore-rect` ou use `--roi`.
