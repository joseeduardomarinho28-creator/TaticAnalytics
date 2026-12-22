# TA-221: câmera fixa automática, sem cliques

## Resumo

**Na Noruega–França, o protótipo passa em todos os itens da meta se o movimento entre quadros for medido por pontos seguidos na grama (Lucas-Kanade, LK).** Com essa medida, a cobertura é de 100%, sem lacuna. **Com a medida ORB da TA-218, o item da lacuna reprova:** a cobertura é de 95,8%, com uma lacuna de 1,03 s. Além disso, o quadro clicado 1738 ficaria sem câmera.

Há duas ressalvas. O mesmo movimento LK inicia e verifica a câmera, então a verificação não é uma prova independente. E **a tabela abaixo não serve de aceite:** os 12 quadros antigos da Noruega já tinham sido vistos em tarefas anteriores. A validação com cliques novos vem a seguir, mas os três clipes são parecidos. Nenhum clique entrou no ajuste, e a melhor variante dispensa o código GPL.

**Com cliques novos, a Argentina–Argélia passou no mesmo critério.** Na candidata principal, só com linhas, a pior mediana foi de 0,22 m, o pior clique, de 0,55 m, e o pior par, de 3,08% nos 8 quadros da TA-131 (seção 6). A calibração dela estava congelada antes dos cliques, com hash publicado; a da variante com detecções não teve hash publicado. A cobertura desse clipe só foi medida com LK.

**Os 3 quadros novos da Noruega também passaram** (611, 1171 e 1748): pior mediana de 0,14 m, pior clique de 0,22 m e pior par de 0,97%. Assim, os 11 quadros novos obrigatórios passaram no critério, com a cobertura medida por LK.

**Decisão do José Eduardo em 22/12/2026:** usar a medida LK na grama para esta câmera, ciente de que o mesmo movimento ajuda a criar e a conferir a calibração (seção 4b). O padrão do pipeline não mudou.

| Noruega–França, 12 quadros clicados | Meta | Com as detecções salvas | Só com as linhas brancas |
|---|---:|---:|---:|
| Pior mediana de um quadro, medida LK | até 1,0 m | 0,14 m | 0,14 m |
| Pior erro de um clique, medida LK | até 2,0 m | 0,29 m | 0,29 m |
| Pior erro nas 18 distâncias combinadas, medida LK | até 5% | 1,99% | 2,02% |
| Cobertura, medida LK | 95% | 100% | 100% |
| Maior lacuna, medida LK | até 0,5 s | nenhuma | nenhuma |
| Cobertura, medida ORB | 95% | 95,8% | 95,8% |
| Maior lacuna, medida ORB | até 0,5 s | **1,03 s (reprova)** | **1,03 s (reprova)** |

- **Sem meio-campo:** com a posição da câmera conhecida, 39 de 39 quadros foram encontrados depois de apagar o meio-campo.
- **Quadro 1717:** o salto não acontece mais. A verificação temporal também rejeita o 1717 antigo da TA-65, e só ele.
- **Licença:** os pesos do PnLCalib podem ser usados sem código GPL. Melhor ainda, a rede neural não foi necessária: as linhas brancas bastaram.

**Recomendação:** seguir com a versão que usa só as linhas brancas, com a medida LK, e testá-la em um clipe de outro tipo antes de generalizar o uso (seção 7). Nada mudou no pipeline.

---

## 1. Licença

Os textos foram lidos nos repositórios em 22/12/2026. Esta é uma leitura técnica, não um parecer jurídico.

| Parte do PnLCalib | Licença | Podemos usar? |
|---|---|---|
| Pesos (`SV_*`, `MV_*`) | [CC BY 4.0](https://github.com/mguti97/PnLCalib#license) | Sim, inclusive em produto, com atribuição aos autores |
| Definição da rede: só `model/cls_hrnet.py` e `model/cls_hrnet_l.py` | MIT, da Microsoft; o README deixa esses dois arquivos fora da GPL | Sim, mantendo o aviso de licença |
| Todo o resto do código, incluindo inferência, pós-processamento, extração dos pontos e tabelas do campo | GPL-2.0 ou posterior | Não no nosso repositório, que é MIT |

- **O alcance da GPL:** ela é a licença do código do PnLCalib como um todo, não só da pasta `utils/`. A pasta `sn_calibration/`, usada só em avaliação, vem de outro projeto e segue os termos dele.
- **Dá para rodar os pesos sem código GPL?** Pelas licenças, sim: a rede tem [origem MIT](https://github.com/HRNet/HRNet-Image-Classification), e falta escrever do zero a inferência, a leitura dos picos do mapa de calor e o restante do pós-processamento. Isso **não foi testado**: nenhuma rede rodou nesta tarefa.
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
5. **Verificação temporal.** A regra e o limite de 0,20 m são os do `camera_motion`. A medida do movimento é outra: LK na grama, a mesma do passo 3, em vez de ORB (seção 4b). Quadro sem vizinho medido é rejeitado. **Nada é copiado, interpolado ou suavizado.**

O modelo de câmera é o da TA-218: posição e lente fixas, com giro, inclinação, rotação e zoom por quadro.

## 3. Resultados

### Cobertura e continuidade, com a medida LK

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

Os 8 quadros da TA-131 passaram no critério; os números estão na seção 6. Antes disso, em três quadros conferidos a olho (447, 1341 e 1640), o desenho cai sobre as linhas.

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

**A aprovação da lacuna depende da medida do movimento.** As poses e o limite são os mesmos nas duas linhas abaixo; só a medida muda. As duas variantes dão o mesmo resultado:

| Medida do movimento | Passos acima de 0,20 m | Maior passo | Aceitos | Maior lacuna | Meta de lacuna |
|---|---:|---:|---:|---:|---|
| LK na grama (este protótipo) | 0 | 0,06 m | 1.767 (100%) | nenhuma | atendida |
| ORB na imagem (TA-218) | 22 | 0,54 m | 1.693 (95,8%) | 30 quadros, 1,03 s | **não atendida** |

As maiores lacunas com ORB são 596–625 e 1733–1762. O comando `compare` refaz esta tabela em 15 s, a partir dos dados salvos (seção "Como reproduzir"). O ORB só foi medido na Noruega.

**O mesmo movimento LK inicia e verifica a câmera.** Ele leva a pose de um quadro ao seguinte e depois serve de referência para conferir o passo entre os dois. Se os pontos da grama errarem juntos, o erro pode passar pelas duas etapas. Entre elas só existe o ajuste às linhas brancas. Por isso, 100% com LK mostra coerência, não prova que a câmera está certa.

Três indícios sugerem que o ORB erra nesses trechos, mas **não provam**:

- Nas lacunas 596–627 (TA-218) e 1733–1762, a câmera da TA-65 difere da nossa em até 0,17 m (mediana de cada quadro). As duas usam as linhas brancas, então o indício é parcial.
- O 1738, dentro de uma das lacunas, tem cliques e erra no máximo 0,18 m.
- Em 596, 611 e 625, o desenho cai sobre as linhas.

Se a ORB fosse a medida adotada, o 1738 ficaria sem câmera, e também os quadros novos 611 e 1748.

**Decisão do José Eduardo em 22/12/2026: usar a medida LK na grama para esta câmera.** A ressalva faz parte da decisão: o mesmo movimento ajuda a criar e a conferir a calibração, então a verificação temporal não é independente. A decisão vale para a câmera fixa deste protótipo. O pipeline continua com o padrão atual, e o resultado ORB continua registrado como reprovado no item da lacuna.

### (c) Licença

Resolvido na seção 1: a variante só com linhas não depende do PnLCalib.

## 5. O que mudou durante o trabalho e o que está congelado

**O que o Git não mostra.** A ordem entre as avaliações e os commits não pode ser conferida pelo Git, porque as avaliações não foram versionadas. A influência dos cliques antigos também não: eles eram conhecidos de tarefas anteriores e podem ter pesado nas escolhas. Os números com eles servem de regressão, **não de aceite**.

**O que mudou depois do primeiro commit (`0c87e5c`):**

- `a76bb60` mudou a busca por direção e zoom, que é o recurso usado quando nenhum início serve. Ela passou a aproximar cada candidato antes do ajuste, a exigir linhas em pelo menos 60% dos pontos visíveis e a ignorar as áreas apagadas no teste sem meio-campo.
- `b57962d` criou a variante só com linhas, também com o mínimo de 60%. Passou ainda a chamar a busca quando não há detecções e o apoio fica abaixo de 60%.

A busca e o mínimo de 60% dela valem para as duas variantes do código atual. Pelo meu registro, a primeira avaliação com cliques veio antes de `a76bb60`, mas isso é relato, não prova.

**Congelado em 22/12/2026, antes de qualquer clique novo da seção 6 ser aberto por este trabalho:**

- **Medida do movimento:** LK na grama, para iniciar e para verificar. A meta de cobertura e de lacuna será julgada com ela, e o resultado ORB será sempre informado ao lado quando existir.
- **Todos os parâmetros:** os do código em `728a73c` e os padrões do `camera_motion`. Eles incluem os filtros de linha e de grama, os pontos LK, os limites de aceite, o mínimo de 60%, as buscas e o limite de 0,20 m.
- **Candidata principal:** a variante só com linhas brancas.
- **Calibrações já geradas:** serão avaliadas estas, sem novo cálculo.

| Item congelado | Identificação |
|---|---|
| `prototype_camera_auto.py` (blob do Git) | `6bff085aa83c7ba5388552d03811e2c7b6c2b3e8` |
| `camera_motion.py` (blob do Git) | `811d78737c0c4928ef5cca87c3658abcdea5b4ec` |
| Calibração da Noruega, só linhas (SHA-256) | `c47aa95a0db98cbcc5787f8dbe7772052326f3d6db6def5f275ebe876aec54f2` |
| Calibração da Argentina, só linhas (SHA-256) | `b157367b7ab6aad9042c71d99596a43f17eb57353c99e2dc130107888e964cf6` |

Se algo disso mudar depois dos cliques, eles deixam de ser novos e será preciso coletar outros.

## 6. Validação nova proposta

São 11 quadros obrigatórios: 3 da Noruega e 8 da Argentina.

- **Noruega:** 611 e 1748 ficam nas lacunas da medida ORB, e 1171 é onde este protótipo e a TA-218 mais diferem. Os quadros 243, 1045 e 1565 são opcionais.
- **Argentina:** são os 8 quadros de validação da TA-131. Assim, os mesmos cliques servem às duas tarefas, e **ninguém precisa clicar duas vezes**. O SHA-256 do vídeo local é igual ao da calibração da TA-131 e ao da nossa evidência (`9e6f2ffb…b10f`).
- **Quadros de ajuste excluídos:** os 14 da TA-131 são 1, 121, 181, 271, 401, 541, 751, 961, 1061, 1121, 1201, 1381, 1581 e 1789. Nenhum está entre os 8. O nosso ajuste não usa clique nenhum.

A TA-131 já estava coletando cliques na Argentina quando o método foi congelado. Até ali, só tinham sido lidos os números dos quadros de ajuste e a identificação do vídeo. **Nenhum clique tinha sido aberto.**

**Situação:** os 11 quadros obrigatórios foram avaliados, e os resultados estão no fim desta seção. Os 3 opcionais da Noruega não foram clicados.

| Clipe | Quadro | Pontos sugeridos | Pares para o item das distâncias |
|---|---:|---|---|
| Noruega | 611 | 2, 5, 6, 8, 9, 27, 28, 35, 36 | 8–9 |
| Noruega | 1171 | 5, 6, 8, 9, 27, 35 | 8–9, 9–6 |
| Noruega | 1748 | 1, 9, 13, 14, 18, 21, 22 | 13–21 |
| Noruega, opcional | 243 | 2, 5, 6, 8, 9, 27, 28, 35, 36 | 8–9, 27–35, 36–28 |
| Noruega, opcional | 1045 | 2, 5, 6, 8, 9, 27, 28, 35, 36 | 8–9, 27–35, 36–28 |
| Noruega, opcional | 1565 | 1, 5, 8, 9, 13, 14, 18, 21, 22 | 8–9, 13–21 |
| Argentina | 151 | 5, 6, 8, 9, 27, 35, 36 | 8–9 |
| Argentina | 331 | 1, 5, 6, 8, 9, 13, 14, 18, 21, 22 | 8–9, 13–21 |
| Argentina | 471 | 1, 5, 6, 8, 9, 13, 14, 18, 21, 22 | 8–9, 13–21 |
| Argentina | 861 | 1, 5, 6, 8, 9, 13, 14, 18, 21, 22 | 8–9, 13–21 |
| Argentina | 1091 | 1, 5, 6, 8, 9, 13, 14, 21, 22 | 8–9, 13–21 |
| Argentina | 1291 | 2, 5, 6, 8, 9, 27, 28, 35, 36 | 8–9, 27–35, 36–28 |
| Argentina | 1481 | 2, 5, 6, 8, 9, 27, 28, 35, 36 | 8–9, 27–35, 36–28 |
| Argentina | 1691 | 2, 5, 6, 8, 9, 27, 28, 35, 36 | 8–9, 27–35, 36–28 |

Os pontos visíveis foram previstos pela câmera, sem conferir jogadores na frente. Se um estiver coberto, use `C` e retire o número; não chute. A marca central (7) ficou fora das sugestões, como na TA-217; ela foi o pior clique em `teste_partida`. Se a TA-131 já tiver clicado outros pontos, valem os dela: todos os cliques salvos entram na conta. Um par sem os dois pontos fica sem medida e não pode ser aprovado.

O critério é o da TA-217, sem mudança: mediana até 1,0 m e máximo até 2,0 m em cada quadro, pares da tabela com erro até 5%, cobertura de 95% e lacuna até 0,5 s.

**Coletar.** Os blocos obrigatórios já foram cumpridos e ficam aqui como registro. Na mesma pasta de saída, o programa pula os quadros já salvos. Não rode os dois ao mesmo tempo.

```powershell
cd "<pasta do seu checkout do TaticAnalytics>\cv_pipeline"  # ajuste antes de colar
$python = "$env:USERPROFILE\.taticanalytics-venv-calib\Scripts\python.exe"
$base = "$env:USERPROFILE\.taticanalytics"
$nor = "$env:USERPROFILE\Downloads\noruega-franca-60s.mp4"
$arg = "$base\outputs\ta65\videos\argentina-argelia-60s.mp4"

# Noruega: 3 quadros
& $python src/validate_calibration.py collect --video $nor `
  --calibration "$base\calibration\noruega-franca-60s" --output "$base\validation\noruega-franca-60s-v3" `
  --frames 611,1171,1748 --frame-points "611:2,5,6,8,9,27,28,35,36" `
  --frame-points "1171:5,6,8,9,27,35" --frame-points "1748:1,9,13,14,18,21,22"

# Noruega, opcional: mais 3 quadros no mesmo arquivo
& $python src/validate_calibration.py collect --video $nor `
  --calibration "$base\calibration\noruega-franca-60s" --output "$base\validation\noruega-franca-60s-v3" `
  --frames 243,1045,1565 --frame-points "243:2,5,6,8,9,27,28,35,36" `
  --frame-points "1045:2,5,6,8,9,27,28,35,36" --frame-points "1565:1,5,8,9,13,14,18,21,22"

# Argentina: deve mostrar True antes de clicar
(Get-FileHash $arg).Hash -eq "9e6f2ffb7dd877002d0946dd517b41844fc0b0e926bab2736fdc5c60e77eb10f"
& $python src/validate_calibration.py collect --video $arg `
  --calibration "$base\calibration\argentina-argelia-60s" --output "$base\validation\argentina-argelia-60s" `
  --frames 151,331,471,861,1091,1291,1481,1691 `
  --frame-points "151:5,6,8,9,27,35,36" --frame-points "331:1,5,6,8,9,13,14,18,21,22" `
  --frame-points "471:1,5,6,8,9,13,14,18,21,22" --frame-points "861:1,5,6,8,9,13,14,18,21,22" `
  --frame-points "1091:1,5,6,8,9,13,14,21,22" --frame-points "1291:2,5,6,8,9,27,28,35,36" `
  --frame-points "1481:2,5,6,8,9,27,28,35,36" --frame-points "1691:2,5,6,8,9,27,28,35,36"
```

**Avaliar, só depois de terminar os cliques.** Primeiro confira se os SHA-256 das calibrações são os da seção 5. Se os cliques da TA-131 estiverem em outra pasta, troque o caminho em `--validation`.

```powershell
$cam = "$base\ta221\out"
Get-FileHash "$cam\noruega-l\camera_calibration.json", "$cam\argentina-l\camera_calibration.json"
& $python src/validate_calibration.py evaluate --camera-calibration "$cam\noruega-l\camera_calibration.json" `
  --validation "$base\validation\noruega-franca-60s-v3" --video $nor --json-output "$base\ta221\noruega-v3.json"
& $python src/validate_calibration.py evaluate --camera-calibration "$cam\argentina-l\camera_calibration.json" `
  --validation "$base\validation\argentina-argelia-60s" --video $arg --json-output "$base\ta221\argentina.json"
```

Os dois blocos foram executados no PowerShell com os vídeos reais e cliques simulados, sem abrir janelas: os 14 quadros foram salvos e avaliados em uma pasta temporária. Para não abrir os cliques da Argentina, o teste usou uma cópia vazia da pasta de calibração dela. As janelas de clique não foram testadas nesse ensaio.

### Resultado da Argentina, com os cliques da TA-131

**A Argentina passou em todos os itens do critério, com a cobertura medida por LK.** O código e os parâmetros são os congelados na seção 5. Só a candidata principal, com linhas brancas, tem a calibração congelada verificável por hash. A variante com detecções foi avaliada com o arquivo já salvo, mas o hash dela não foi publicado antes dos cliques; os números dela servem só de comparação. Nenhum clique foi retirado ou refeito.

| Item | Meta | Só linhas (candidata principal) | Com detecções |
|---|---:|---:|---:|
| Pior mediana de um quadro | até 1,0 m | 0,22 m | 0,22 m |
| Pior erro de um clique | até 2,0 m | 0,55 m | 0,54 m |
| Pior erro nos 18 pares da tabela | até 5% | 3,08% | 3,09% |
| Quadros clicados sem câmera | 0 | 0 | 0 |
| Cobertura, medida LK | 95% | 100% | 100% |
| Maior lacuna, medida LK | até 0,5 s | nenhuma | nenhuma |
| Cobertura e lacuna, medida ORB | 95% e 0,5 s | não medido | não medido |

Por quadro, na variante só com linhas:

| Quadro | Cliques | Mediana / máximo (m) | Pares |
|---:|---:|---:|---|
| 151 | 7 | 0,19 / 0,38 | 8–9: 0,22% |
| 331 | 10 | 0,15 / 0,43 | 8–9: 0,15%; 13–21: 1,31% |
| 471 | 10 | 0,20 / 0,38 | 8–9: 0,25%; 13–21: 1,13% |
| 861 | 10 | 0,22 / 0,55 | 8–9: 0,12%; 13–21: 1,18% |
| 1091 | 9 | 0,16 / 0,36 | 8–9: 0,09%; 13–21: 0,70% |
| 1291 | 11 | 0,18 / 0,42 | 8–9: 0,31%; 27–35: 1,41%; 36–28: 3,08% |
| 1481 | 10 | 0,20 / 0,37 | 8–9: 0,47%; 27–35: 1,89%; 36–28: 3,07% |
| 1691 | 11 | 0,18 / 0,43 | 8–9: 0,17%; 27–35: 0,78%; 36–28: 3,06% |

- **Todas as distâncias:** nenhuma das 78 conhecidas passa de 5%. A pior dá 3,58% (32–33 no quadro 1691).
- **Pontos diferentes dos sugeridos:** no 861 entrou o 15 no lugar do 22. O 1291 ganhou 13 e 32; o 1481, 32; o 1691, 32 e 33. Os 78 cliques entraram na conta. O pior deles é o 15 do 861.
- **Erro que se repete:** o par 36–28 dá cerca de 3,1% nos três quadros em que aparece. Passa na meta, mas a repetição sugere um desvio sistemático, não ruído aleatório. Ele pode vir da câmera naquela área ou de um viés de clique, como marcar esses pontos sempre um pouco para o mesmo lado. A causa não foi investigada.
- **Ordem no tempo:** o congelamento foi registrado em `f0b22ba`, às 14:34. Pelas datas dos arquivos locais, a pasta de cliques foi criada às 14:46 e salva pela última vez às 14:58. Essas datas não podem ser conferidas pelo Git.
- **Arquivo avaliado:** `validation_points.json`, SHA-256 `83c2ce4c823db2d00c091c0a1fc4ed0755963588f675d11462fc5457975527c6`.
- **O que isto não prova:** a Argentina usa o mesmo tipo de câmera e de transmissão dos outros clipes. O resultado também não mostra qual medida, LK ou ORB, está certa.

### Resultado da Noruega, com os 3 quadros novos

**A Noruega passou em todos os itens do critério, com a cobertura medida por LK.** O código, os parâmetros e a calibração da candidata principal são os congelados na seção 5, com os hashes conferidos. A variante com detecções serve só de comparação, porque o hash dela não foi publicado antes dos cliques. Nenhum clique foi retirado ou refeito, e os pontos são os sugeridos.

| Item | Meta | Só linhas (candidata principal) | Com detecções |
|---|---:|---:|---:|
| Pior mediana de um quadro | até 1,0 m | 0,14 m | 0,14 m |
| Pior erro de um clique | até 2,0 m | 0,22 m | 0,21 m |
| Pior erro nos 4 pares da tabela | até 5% | 0,97% | 0,97% |
| Quadros clicados sem câmera, medida LK | 0 | 0 | 0 |
| Cobertura, medida LK | 95% | 100% | 100% |
| Maior lacuna, medida LK | até 0,5 s | nenhuma | nenhuma |
| Cobertura, medida ORB | 95% | 95,8% | 95,8% |
| Maior lacuna, medida ORB | até 0,5 s | **1,03 s (reprova)** | **1,03 s (reprova)** |

Por quadro, na variante só com linhas:

| Quadro | Cliques | Mediana / máximo (m) | Pares |
|---:|---:|---:|---|
| 611 | 9 | 0,14 / 0,22 | 8–9: 0,08% |
| 1171 | 6 | 0,12 / 0,16 | 8–9: 0,40%; 9–6: 0,69% |
| 1748 | 7 | 0,12 / 0,16 | 13–21: 0,97% |

- **Todas as distâncias:** nenhuma das 20 conhecidas passa de 5%. A pior dá 1,80%, no par 36–28 do quadro 611. Esse par não estava na tabela de pares desse quadro.
- **Trechos em que o ORB reprova:** 611 e 1748 ficam nas duas maiores lacunas do ORB, e a câmera acerta os cliques nos dois. Isso reforça a suspeita de que o ORB erra ali, mas são só dois quadros. Com ORB, eles ficariam sem câmera, e o critério também reprovaria por isso.
- **Ordem no tempo:** pelas datas dos arquivos locais, a pasta de cliques foi criada às 15:06 e salva pela última vez às 15:11, depois do congelamento (14:34). O Git não comprova essas datas.
- **Arquivo avaliado:** `validation_points.json`, SHA-256 `faefc0b1c0322e7af55d283af4e88f3301db1f97a7f2731dfad4a32c46cb872e`.
- **O que isto não prova:** os cliques são novos, mas o clipe é o mesmo usado no desenvolvimento.

## 7. Recomendação e próximos passos

1. **Testar um clipe diferente:** com corte, replay, outra câmera ou outro estádio. É o maior risco em aberto.
2. **Criar o método no pipeline em outra tarefa,** com a medida LK, opcional e desligado por padrão.
3. **Deixar o PnLCalib como reserva.** Só vale reescrever a leitura dos pesos se as linhas falharem em algum clipe.

## Limitações

- **São três clipes de cerca de 1 min, do mesmo tipo:** câmera principal alta, imagem nítida, sem cortes. O bom resultado pode não se repetir em outra transmissão.
- O programa supõe uma câmera parada, do lado de baixo do campo (y maior que 68 m), e um campo de 105 × 68 m.
- Um dos dois lugares de partida da variante só com linhas (150 m; 60 m de altura) termina em uma câmera errada. O programa a descarta porque ela explica poucas linhas. Câmeras longe desses dois lugares não foram testadas.
- O mesmo movimento LK inicia e verifica o quadro (seção 4b). Falta uma verificação temporal independente que passe na meta: a ORB reprova no item da lacuna.
- O ORB não foi medido em `teste_partida` nem na Argentina. A cobertura de 100% nesses clipes vale só para a medida LK.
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
# LK e ORB nas mesmas poses. O primeiro comando gera as correspondências ORB da TA-218 (cerca de 20 min)
# O ORB usado aqui é o movimento entre quadros vizinhos; os cliques dessa pasta não entram nele nem nas poses
& $python scripts/prototype_camera_motion_3d.py extract --calibration "$env:USERPROFILE\.taticanalytics\calibration\noruega-franca-60s" `
  --video $video --work "$temp\orb" --threads 2
& $python scripts/prototype_camera_auto.py compare --work "$temp\evidencia" --matches "$temp\orb" --roi 0,60,1920,1140 --fps 29.075 --output "$temp\linhas"
# Erro nos cliques, depois de tudo pronto
& $python src/validate_calibration.py evaluate --camera-calibration "$temp\linhas\camera_calibration.json" `
  --validation "$env:USERPROFILE\.taticanalytics\validation\noruega-franca-60s" --video $video --json-output "$temp\erros.json"
# Testes com dados sintéticos
& $python -m unittest tests/test_prototype_camera_auto.py
```

O `compare` grava `compare_report.json` ao lado da calibração, com os passos, a cobertura e a lista de lacunas de cada medida. As correspondências ORB são arquivos *pickle*: abra só as que você mesmo gerou.

Em `teste_partida`, a área útil é `--roi 100,58,1820,1022`, com `--ignore 1510,955,1820,1022` e `--ignore 1795,860,1820,940`.

Nenhum vídeo, quadro, clique, detecção, JSON de partida ou peso foi versionado.
