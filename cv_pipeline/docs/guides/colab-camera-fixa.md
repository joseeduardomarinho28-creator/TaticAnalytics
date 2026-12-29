# Comparar a câmera fixa com o método atual no Colab

O notebook [`ta222_camera_fixa_colab.ipynb`](../../notebooks/ta222_camera_fixa_colab.ipynb) roda o pipeline completo nos clipes da Noruega e da Argentina, com a calibração atual (`orb_keyframe`) e com a câmera fixa (`fixed_camera`). Detectores, área útil e regras são os mesmos.

A comparação já foi executada: veja os [resultados](../research/ta222-verificacoes.md#f-pipeline-completo).

**Tempo:** são quatro execuções de cerca de 1.770 quadros. Na T4 do Kaggle, o pipeline levou cerca de 1,3 s por quadro, o que daria perto de 2 h 40 min. No Colab, a soma do tempo do pipeline nas quatro execuções foi de 2 h 36 min, sem contar a preparação da sessão. O modelo da GPU do Colab não foi registrado, então esse tempo não serve para comparar com a T4 do Kaggle.

## Passo a passo

1. **Gerar o zip das calibrações** no PowerShell:

   ```powershell
   $c = "$env:USERPROFILE\.taticanalytics\calibration"
   Compress-Archive -Force -DestinationPath "$env:USERPROFILE\Downloads\calibracoes.zip" `
     -Path "$c\noruega-franca-60s", "$c\argentina-argelia-60s"
   ```

2. **Abrir o notebook** em [colab.research.google.com](https://colab.research.google.com): `Arquivo` → `Fazer upload de notebook`.
3. **Escolher a GPU** em `Ambiente de execução` → `Alterar o tipo de ambiente de execução` → T4 ou L4.
4. **Rodar a seção 1**, que baixa a versão mais recente do PR 374 e mostra o commit usado, e a primeira célula da seção 2.
5. **Enviar cinco arquivos** para `/content/entrada`, arrastando para o painel de arquivos. O Drive não é usado.

   | Arquivo | Onde está, em `%USERPROFILE%` |
   |---|---|
   | `noruega-franca-60s.mp4`, `argentina-argelia-60s.mp4` | `.taticanalytics\outputs\ta65\videos` |
   | `football-player-detection-v9.pt`, `football-ball-detection-v2.pt` | `.taticanalytics\models` |
   | `calibracoes.zip` | `Downloads` |

6. **Rodar o resto, em ordem.** A conferência dos arquivos para se algum envio estiver incompleto. Deixe a aba aberta. Se a seção 3 parar, rode a mesma célula de novo.
7. **Baixar `ta222-resultados.zip`** na última célula e guardar em `.taticanalytics\ta222`. Ao fechar a sessão, o Colab apaga os arquivos.

## O que comparar

| Linha da tabela | Significado |
|---|---|
| `uncalibrated_frames` | Quadros sem calibração, que saem vazios |
| `players_mean`, `players_median` | Jogadores por quadro |
| `ball_frames`, `ball_percent` | Quadros com bola |
| `possession_team_1_s`, `possession_team_2_s` | Posse em segundos, calculada pelo Java |
| `..._common` | Jogadores e bola só nos quadros calibrados pelos dois métodos (a posse não tem essa versão) |

- **Os números mostram o que muda, não qual está certo.** Não há verdade de jogadores nem de posse nesses clipes.
- `team_1` e `team_2` podem sair trocados entre as execuções. Confira as cores em `summary.json` antes de comparar a posse de cada time.
- Se a câmera fixa falhar em um clipe, a célula mostra `FALHOU` e segue para o próximo.
