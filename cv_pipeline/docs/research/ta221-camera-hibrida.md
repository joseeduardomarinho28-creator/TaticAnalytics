# TA-221: câmera fixa automática, sem cliques

## Resumo

**Funcionou nos três clipes disponíveis, e dá para dispensar o código GPL.** O protótipo passou em todos os itens da meta na Noruega–França, sem usar nenhum clique no ajuste. **Isso ainda não é aceite:** os cliques já tinham sido vistos em tarefas anteriores, e os três clipes são parecidos.

| Noruega–França, 12 quadros clicados | Meta | Com as detecções salvas | Só com as linhas brancas |
|---|---:|---:|---:|
| Pior mediana de um quadro | até 1,0 m | 0,14 m | 0,14 m |
| Pior erro de um clique | até 2,0 m | 0,29 m | 0,29 m |
| Pior erro nas 18 distâncias combinadas | até 5% | 1,99% | 2,02% |
| Cobertura | 95% | 100% | 100% |
| Maior lacuna | até 0,5 s | nenhuma | nenhuma |

- **Sem meio-campo:** com a posição da câmera conhecida, 39 de 39 quadros foram encontrados depois de apagar o meio-campo.
- **Quadro 1717:** o salto não acontece mais. A verificação temporal também rejeita o 1717 antigo da TA-65, e só ele.
- **Licença:** os pesos do PnLCalib podem ser usados sem código GPL. Melhor ainda, a rede neural não foi necessária: as linhas brancas bastaram.

**Recomendação:** seguir com a versão que usa só as linhas brancas, e clicar os 12 quadros novos da seção 6 antes de qualquer decisão de uso. Nada mudou no pipeline.

---

## 1. Licença

Os textos foram lidos nos repositórios em 22/12/2026. Esta é uma leitura técnica, não um parecer jurídico.

| Parte do PnLCalib | Licença | Podemos usar? |
|---|---|---|
| Pesos (`SV_*`, `MV_*`) | [CC BY 4.0](https://github.com/mguti97/PnLCalib#license) | Sim, inclusive em produto, com atribuição aos autores |
| Definição da rede (`model/cls_hrnet*.py`) | MIT, da Microsoft; o README a deixa fora da GPL | Sim, mantendo o aviso de licença |
| Extração dos pontos e tabelas do campo (`utils/`) | GPL-2.0 ou posterior | Não no nosso repositório, que é MIT |

- **Dá para rodar os pesos sem código GPL?** Pelas licenças, sim: a rede tem [origem MIT](https://github.com/HRNet/HRNet-Image-Classification), e falta escrever a nossa leitura dos picos do mapa de calor. Isso **não foi testado**: nenhuma rede rodou nesta tarefa.
- **E as detecções salvas?** Elas saíram de uma execução local que usou o código GPL. Em geral, a [GPL não alcança a saída de um programa](https://www.gnu.org/licenses/gpl-faq.html#WhatCaseIsOutputGPL). Os arquivos ficaram fora do repositório.
- **O que este protótipo usa do PnLCalib:** só a saída salva, e apenas na variante com detecções. O significado de cada número foi descoberto aqui, vendo onde os pontos caem na imagem. As tabelas GPL não foram abertas nem copiadas. Sete pontos foram identificados, e outros oito são usados só como "algum lugar do círculo central".
- **Alternativas com rede:** o [TVCalib](https://github.com/MM4SPA/tvcalib) tem código MIT, mas a licença dos pesos não foi confirmada. O mesmo vale para os pesos do modelo do [Roboflow](https://github.com/roboflow/sports).
- **Alternativa sem rede:** a variante só com linhas não usa pesos, detecções nem código de terceiros além de NumPy e OpenCV.

## 2. Como funciona

1. **Evidência.** O vídeo é lido uma vez. De cada quadro ficam as faixas claras e finas com grama dos dois lados e o movimento da grama desde o quadro anterior.
2. **Posição e lente, uma vez por clipe.** Vale para o clipe inteiro e pode ser salva e reaproveitada (`--camera`).
   - *Com detecções:* 40 quadros espalhados dão a primeira estimativa, e as linhas brancas a corrigem.
   - *Só com linhas:* a busca parte de dois lugares prováveis de uma câmera principal, em 12 quadros.
3. **Direção e zoom, quadro a quadro.** O início vem das detecções ou do movimento da grama. O ajuste encaixa o desenho do campo nas linhas. Se nada servir, uma busca varre todas as direções e zooms.
4. **Aceite do quadro.** Exige linhas suficientes, em mais de uma direção, e erro previsto de até 0,5 m no gramado.
5. **Verificação temporal.** É a do `camera_motion`, sem mudança, com o limite de 0,20 m. Quadro sem vizinho medido é rejeitado. **Nada é copiado, interpolado ou suavizado.**

O modelo de câmera é o da TA-218: posição e lente fixas, com giro, inclinação, rotação e zoom por quadro.

## 3. Resultados

### Cobertura e continuidade

| Clipe | Variante | Quadros aceitos | Maior passo entre vizinhos | Posição (x; y; altura), em m |
|---|---|---:|---:|---|
| Noruega–França | detecções | 1.767 de 1.767 | 0,06 m | 54,0; 141,7; 49,4 |
| Noruega–França | só linhas | 1.767 de 1.767 | 0,06 m | 54,0; 141,8; 49,5 |
| `teste_partida` | detecções | 1.248 de 1.248 | 0,16 m | 52,9; 140,3; 44,7 |
| `teste_partida` | só linhas | 1.248 de 1.248 | 0,16 m | 52,9; 140,4; 44,8 |
| Argentina–Argélia | detecções | 1.789 de 1.789 | 0,11 m | 53,0; 140,5; 44,8 |
| Argentina–Argélia | só linhas | 1.789 de 1.789 | 0,11 m | 53,1; 140,5; 44,8 |

As duas variantes quase coincidem: a diferença mediana fica entre 0,005 e 0,009 m, e o pior ponto dos três clipes, em 0,06 m. Elas usam as mesmas linhas, então isso mostra que o início não importa, não que a posição esteja certa.

### Erro nos cliques da Noruega–França

Mediana / máximo, em metros. As colunas da TA-65 e da TA-218 vêm do relatório da TA-217 (PR #364).

| Quadro | Detecções | Só linhas | TA-65 | TA-218 |
|---:|---:|---:|---:|---:|
| 82 | 0,12 / 0,24 | 0,12 / 0,25 | 0,16 / 0,33 | – |
| 403 | 0,14 / 0,16 | 0,14 / 0,16 | 0,15 / 0,41 | – |
| 563 | 0,14 / 0,19 | 0,14 / 0,19 | 0,19 / 0,32 | – |
| 724 | 0,10 / 0,17 | 0,11 / 0,18 | 0,16 / 0,33 | 0,11 / 0,23 |
| 884 | 0,13 / 0,27 | 0,12 / 0,28 | 0,13 / 0,38 | – |
| 1205 | 0,06 / 0,19 | 0,06 / 0,20 | 0,15 / 0,22 | – |
| 1212 | 0,09 / 0,15 | 0,10 / 0,16 | 0,14 / 0,20 | 0,14 / 0,61 |
| 1366 | 0,11 / 0,29 | 0,12 / 0,29 | 0,15 / 0,32 | 0,09 / 0,22 |
| 1526 | 0,12 / 0,19 | 0,12 / 0,19 | 0,14 / 0,33 | 0,09 / 0,22 |
| 1680 | 0,13 / 0,20 | 0,12 / 0,20 | 0,20 / 0,36 | 0,14 / 0,31 |
| 1687 | 0,11 / 0,20 | 0,10 / 0,20 | 0,21 / 0,32 | – |
| 1738 | 0,12 / 0,18 | 0,12 / 0,18 | 0,23 / 0,34 | 0,21 / 0,37 |

As 18 distâncias são as nove combinadas em cada uma das duas validações. Nenhuma das 110 distâncias conhecidas passa de 5%; a pior dá 2,2%.

### Segundo clipe com cliques: `teste_partida`

Nos cinco quadros, a pior mediana é 0,27 m e o pior erro, 1,26 m. As duas variantes empatam. **O item das distâncias não passa por inteiro:** 3 das 73 passam de 5% (11,9%, 11,1% e 5,3%).

As três usam a marca central, que também é o pior clique (1,26 m no quadro 57). A calibração manual desse clipe erra 1,00 m no mesmo clique e passa de 5% em quatro distâncias. O clique é o principal suspeito, mas isso não foi provado. Ele não foi removido da conta.

### Argentina–Argélia

Não há cliques, então **não há erro em metros**. Em três quadros conferidos a olho (447, 1341 e 1640), o desenho cai sobre as linhas.

## 4. Os pontos fracos

### (a) Quadro sem meio-campo

**Resolvido no teste, com o meio-campo apagado por software.** Em 39 quadros da Noruega, tudo a até 12 m da linha do meio foi apagado, e as detecções também. O programa recebeu só a posição e a lente do clipe, sem quadro anterior.

- Achou os 39 quadros. A diferença para o resultado completo teve mediana de 0,06 m e máximo de 0,19 m.
- Nos 12 quadros clicados, a pior mediana foi 0,17 m e o pior erro, 0,29 m.
- A posição não depende do fim do clipe: estimada só com os primeiros 1.300 quadros, mudou 4 cm.

**Limite do teste:** a região apagada foi definida pela própria câmera avaliada, e a posição veio de quadros com meio-campo. Um clipe que nunca mostra o meio-campo não foi testado. Nesse caso, a variante com detecções para e pede uma câmera conhecida; a variante só com linhas pode tentar.

### (b) O salto do quadro 1717

- No protótipo, o passo no 1717 é de 0,02 m. O programa compara dois inícios independentes e fica com o que explica mais linhas.
- A verificação foi testada com o erro real: aplicada ao arquivo antigo da TA-65, rejeita o 1717 e mantém os outros 1.766. Um teste sintético também confere que o quadro rejeitado fica vazio.

**A lacuna de 1,10 s da TA-218 parece ter sido um alarme falso.** A verificação depende de como se mede o movimento entre quadros. Na mesma câmera deste protótipo:

| Medida do movimento | Passos acima de 0,20 m | Aceitos | Maior lacuna |
|---|---:|---:|---:|
| Pontos seguidos na grama (este protótipo) | 0 | 100% | nenhuma |
| Pontos ORB da imagem (TA-218) | 22 | 95,8% | 1,03 s |

Três indícios apontam para a medida ORB:

- Nas duas maiores lacunas (596–627 e 1733–1762), a câmera da TA-65 difere da nossa em até 0,17 m (mediana de cada quadro). As duas usam as linhas brancas, então o indício é parcial.
- O 1738, dentro de uma das lacunas, tem cliques e erra no máximo 0,18 m.
- Em 596, 611 e 625, o desenho cai sobre as linhas.

**Com a medida ORB, a meta de lacuna não seria atingida.** O limite é o mesmo; o que mudou foi a medida. Essa troca precisa de aprovação explícita antes de ir para o pipeline.

### (c) Licença

Resolvido na seção 1: a variante só com linhas não depende do PnLCalib.

## 5. O que foi decidido antes e depois de ver os erros

- O método e os limites de aceite foram versionados (`0c87e5c`) **antes** da primeira avaliação com cliques. Nenhum foi mudado depois na variante com detecções.
- **Depois** dessa avaliação, entraram a busca por direção (`a76bb60`) e a variante só com linhas (`b57962d`). As mudanças vieram do teste sem meio-campo e das linhas explicadas, não dos erros nos cliques.
- Mesmo assim, os cliques eram conhecidos de tarefas anteriores. Os números servem de regressão, **não de aceite final**.

## 6. Validação nova proposta

São 12 quadros sem clique. Os da Noruega cobrem os trechos mais duvidosos: 611 e 1748 ficam nas lacunas da medida ORB, e 1171 é onde este protótipo e a TA-218 mais diferem. O segundo clipe é o Argentina–Argélia, que nunca teve cliques.

| Clipe | Quadro | Pontos | Pares para o item das distâncias |
|---|---:|---|---|
| Noruega | 243 | 2, 5, 6, 8, 9, 27, 28, 35, 36 | 8–9, 27–35, 36–28 |
| Noruega | 611 | 2, 5, 6, 8, 9, 27, 28, 35, 36 | 8–9 |
| Noruega | 1045 | 2, 5, 6, 8, 9, 27, 28, 35, 36 | 8–9, 27–35, 36–28 |
| Noruega | 1171 | 5, 6, 8, 9, 27, 35 | 8–9, 9–6 |
| Noruega | 1565 | 1, 5, 8, 9, 13, 14, 18, 21, 22 | 8–9, 13–21 |
| Noruega | 1748 | 1, 9, 13, 14, 18, 21, 22 | 13–21 |
| Argentina | 150 | 5, 6, 8, 9, 27, 35, 36 | 8–9 |
| Argentina | 447 | 1, 5, 6, 8, 9, 13, 14, 21, 22 | 8–9, 13–21 |
| Argentina | 745 | 1, 5, 6, 8, 9, 13, 14, 21, 22 | 8–9, 13–21 |
| Argentina | 1043 | 1, 5, 6, 8, 9, 13, 14, 21, 22 | 8–9, 13–21 |
| Argentina | 1341 | 2, 5, 6, 8, 9, 13, 27, 28, 35 | 8–9 |
| Argentina | 1640 | 2, 5, 6, 8, 9, 27, 28, 35, 36 | 8–9, 27–35, 36–28 |

Os pontos visíveis foram previstos pela câmera, sem conferir jogadores na frente. Se um estiver coberto, use `C` e retire o número; não chute. O critério é o da TA-217, sem mudança. **O código deve ficar congelado até a avaliação.**

```powershell
cd "<pasta do seu checkout do TaticAnalytics>\cv_pipeline"  # ajuste antes de colar
$python = "$env:USERPROFILE\.taticanalytics-venv-calib\Scripts\python.exe"
$base = "$env:USERPROFILE\.taticanalytics"

# Noruega
& $python src/validate_calibration.py collect --video "$env:USERPROFILE\Downloads\noruega-franca-60s.mp4" `
  --calibration "$base\calibration\noruega-franca-60s" --output "$base\validation\noruega-franca-60s-v3" `
  --frames 243,611,1045,1171,1565,1748 `
  --frame-points "243:2,5,6,8,9,27,28,35,36" --frame-points "611:2,5,6,8,9,27,28,35,36" `
  --frame-points "1045:2,5,6,8,9,27,28,35,36" --frame-points "1171:5,6,8,9,27,35" `
  --frame-points "1565:1,5,8,9,13,14,18,21,22" --frame-points "1748:1,9,13,14,18,21,22"

# Argentina: o primeiro comando só cria a pasta que a ferramenta exige, sem cliques de ajuste
$arg = "$base\outputs\ta65\videos\argentina-argelia-60s.mp4"
& $python src/keyframes.py extract --video $arg --output "$base\calibration\argentina-argelia-60s" --frames 1
& $python src/validate_calibration.py collect --video $arg `
  --calibration "$base\calibration\argentina-argelia-60s" --output "$base\validation\argentina-argelia-60s" `
  --frames 150,447,745,1043,1341,1640 `
  --frame-points "150:5,6,8,9,27,35,36" --frame-points "447:1,5,6,8,9,13,14,21,22" `
  --frame-points "745:1,5,6,8,9,13,14,21,22" --frame-points "1043:1,5,6,8,9,13,14,21,22" `
  --frame-points "1341:2,5,6,8,9,13,27,28,35" --frame-points "1640:2,5,6,8,9,27,28,35,36"
```

## 7. Recomendação e próximos passos

1. **Clicar os 12 quadros novos** e avaliar a variante só com linhas, sem mexer no código.
2. **Testar um clipe diferente:** com corte, replay, outra câmera ou outro estádio. É o maior risco em aberto.
3. **Se passar, decidir a troca da medida de movimento** (seção 4b) e criar o método no pipeline, opcional e desligado por padrão.
4. **Deixar o PnLCalib como reserva.** Só vale reescrever a leitura dos pesos se as linhas falharem em algum clipe.

## Limitações

- **São três clipes de cerca de 1 min, do mesmo tipo:** câmera principal alta, imagem nítida, sem cortes. O bom resultado pode não se repetir em outra transmissão.
- O programa supõe uma câmera parada, do lado de baixo do campo (y maior que 68 m), e um campo de 105 × 68 m.
- Um dos dois lugares de partida da variante só com linhas (150 m; 60 m de altura) termina em uma câmera errada. O programa a descarta porque ela explica poucas linhas. Câmeras longe desses dois lugares não foram testadas.
- O mesmo movimento da grama serve para iniciar o quadro e para verificá-lo. O ajuste às linhas separa as duas etapas, mas elas não são totalmente independentes.
- A busca de linhas depende de grama verde e linhas claras. Neve, sombra forte e vídeo muito comprimido não foram testados.
- O pipeline não foi rodado. O efeito em jogadores, bola e métricas não foi medido.

## Como reproduzir

Um processo por comando e até 2 threads do OpenCV. Só NumPy e OpenCV, nas versões do projeto. A leitura do vídeo levou cerca de 3 min por clipe; o cálculo, de 2 a 5 min.

```powershell
$env:OPENBLAS_NUM_THREADS = 2
$temp = "$env:TEMP\ta221"
$video = "<pasta-do-video>\noruega-franca-60s.mp4"
$deteccoes = "$env:USERPROFILE\.taticanalytics\outputs\ta65\resultado\ta65\noruega-franca-60s\detections.jsonl.gz"

& $python scripts/prototype_camera_auto.py extract --video $video --roi 0,60,1920,1140 --work "$temp\evidencia"
# Só com as linhas brancas
& $python scripts/prototype_camera_auto.py solve --work "$temp\evidencia" --roi 0,60,1920,1140 --fps 29.075 --output "$temp\linhas"
# Com as detecções salvas
& $python scripts/prototype_camera_auto.py solve --work "$temp\evidencia" --roi 0,60,1920,1140 --fps 29.075 --landmarks $deteccoes --output "$temp\deteccoes"
# Sem o meio-campo
& $python scripts/prototype_camera_auto.py ablate --work "$temp\evidencia" --output "$temp\deteccoes" --frames 82,403,1205,1687
# Erro nos cliques, depois de tudo pronto
& $python src/validate_calibration.py evaluate --camera-calibration "$temp\linhas\camera_calibration.json" `
  --validation "$env:USERPROFILE\.taticanalytics\validation\noruega-franca-60s" --video $video --json-output "$temp\erros.json"
# Testes com dados sintéticos
& $python -m unittest tests/test_prototype_camera_auto.py
```

Em `teste_partida`, a área útil é `--roi 100,58,1820,1022`, com `--ignore 1510,955,1820,1022` e `--ignore 1795,860,1820,940`.

Nenhum vídeo, quadro, clique, detecção, JSON de partida ou peso foi versionado.
