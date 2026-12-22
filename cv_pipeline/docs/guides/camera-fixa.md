# Câmera fixa automática (`fixed_camera`)

Método **opcional e desligado por padrão** (TA-222). Calibra o clipe só com as linhas brancas do campo, sem cliques. É a variante "só com linhas" da [TA-221](../research/ta221-camera-hibrida.md).

**Quando usar:** câmera principal parada, em um ponto alto atrás da lateral de baixo (`y > 68 m`), campo de 105 × 68 m e clipe sem cortes. **Fora disso, use os quadros-chave.** O método só foi medido em três clipes de cerca de 1 min, todos desse tipo.

## Como ligar

Use `configs/camera.fixed_camera.json` e **não** passe `--calibration`:

```powershell
# Só a calibração (cerca de 4 min por clipe de 1 min, em CPU)
python src/camera_motion.py --video <clipe.mp4> --config configs/camera.fixed_camera.json `
  --roi 0,60,1920,1140 --no-video --output <pasta-de-saida>

# Pipeline completo
python scripts/run_pipeline.py --video <clipe.mp4> --config configs/camera.fixed_camera.json `
  --roi 0,60,1920,1140 --model <pessoas.pt> --ball-model <bola.pt> `
  --work-dir <pasta-de-trabalho> --output <tracking.json>
```

- A `--roi` do exemplo é a dos clipes da Noruega e da Argentina. Ajuste-a ao seu vídeo e use `--ignore` para cobrir placar e marcas d'água.
- O `camera_calibration.json` gerado pode ser reaproveitado com `--calibration`, sem o `--config`.
- Para publicar no app com a calibração, use `--work-dir` ou o arquivo pronto.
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

## O que acontece quando falha

- **Não achou a câmera:** a execução para com erro antes de rodar os detectores. São necessários pelo menos 4 dos 12 quadros de acordo com a mesma posição. Alternativas: calibrar com quadros-chave ou passar um `camera_calibration.json` pronto. O programa não troca de método sozinho.
- **Quadro sem confiança:** fica sem matriz, com o motivo em `reason`, e sai com `entities: []`. Nada é copiado, interpolado ou suavizado.
- **Nenhum quadro aceito:** a execução para com erro.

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

## Limites

- **A verificação temporal não é independente.** O mesmo movimento LK inicia e confere cada quadro. Com a medida ORB, a Noruega teve 95,8% de cobertura e uma lacuna de 1,03 s, acima da meta de 0,5 s. O uso do LK foi decidido pelo José Eduardo em 22/12/2026.
- **Câmera quase parada pode não iniciar.** Em clipes sintéticos com só 5° a 14° de giro, a estimativa da posição falhou em parte dos testes; em geral parou com erro. Um clipe real desse tipo não foi testado.
- **Grama com textura muito contrastada** pode ser confundida com linha. Isso apareceu em um clipe sintético.
- Limites em pixels foram ajustados para vídeos de 1920 × 1200 ou parecidos. Outras resoluções não foram medidas.
- O efeito em jogadores por quadro, bola e posse ainda não foi medido.
